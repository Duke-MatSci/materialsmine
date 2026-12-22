import os
import json
import math
import datetime

from flask import request, Blueprint, jsonify,  Response

from app.trive import (
    update_line_chart, estimate_tg,
    SMOOTHNESS_DEFAULT, RELATIVE_ERROR_DEFAULT, SWEEP_FREQUENCY_DEFAULT,
    BT_FREQUENCY_DOMAIN_MESSAGE,
)
from app.trive.figures import SHOWN_COLUMN
from app.utils.util import token_required, upload_init, request_logger, log_errors
from app.config import Config

trive = Blueprint("trive", __name__, url_prefix="/tri-ve")


def check_file_exists(file_name):
    """
    Checks if a file exists.

    Args:
        file_name (str): The name of the file to check.

    Returns:
        bool: True if the file exists, False otherwise.
    """
    file_path = os.path.join(Config.FILES_DIRECTORY, file_name)
    return os.path.exists(file_path)


def as_float_or_none(value, name):
    """
    Coerce an optional request field to float, keeping None as None.

    The Tg input is a text field, and the client sends text that is not a
    number, such as "12o", as typed; other callers may send a number as the
    string "20". Raises ValueError (the routes' 400 path) as as_float does.
    """
    if value is None:
        return None
    return as_float(value, name)


def as_float(value, name):
    """
    Coerce a required request field to float.

    The fit controls are number inputs, and an emptied number input travels
    as the string '' (v-model.number cannot coerce ''), so without this the
    range guards below compare a str to an int and die as a 500. Raises
    ValueError (the routes' 400 path) when the value is not a number. The
    message is shown to the user and opens with name, so name is either the
    request field or the words the interface uses for it.
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number; got {value!r}")


@trive.route('/extract/', methods=['POST'])
@log_errors
@request_logger
@token_required
def extract_data_from_file(request_id):
    """
    This function is the endpoint for extracting data from a file. It takes in a request ID as a parameter.
    The function first checks if the file exists and returns a 404 error if it doesn't. It then validates the 
    input parameters: number_of_prony, model, and fit_settings. If any of these parameters are invalid, the 
    function returns a 400 error. Next, it checks if the file is empty and returns a 400 error if it is. 
    The function then calls the update_line_chart function to generate the required chart data. The chart data 
    is then structured into a dictionary and returned as a JSON response along with other metadata such as 
    start time, end time, latency, and request ID. If any exceptions occur during the execution of the function,
    appropriate error messages are returned as JSON responses. 

    A shift-factor file that the request uses and that does not exist is a 404
    too.
    """
    try:
        start_time = datetime.datetime.now()
        data = request.get_json()
        file_name = data.get('file_name')
        # Absent or null: the server sizes the grid from the fitted span.
        number_of_prony = data.get('number_of_prony')
        # Absent: the frontend's defaults. The client sends smoothness and
        # relative_error every time, so only other callers rely on these; an
        # explicit null is a 400, not an omission.
        smoothness = as_float(data.get('smoothness', SMOOTHNESS_DEFAULT), 'smoothness')
        fit_settings = data.get('fit_settings', False)
        domain = data.get('domain', 'frequency')
        relative_error = as_float(data.get('relative_error', RELATIVE_ERROR_DEFAULT), 'relative_error')
        # Multiplier on the file's own error columns; the client sends both
        # this and relative_error every time, and update_line_chart consumes
        # whichever matches the upload's shape. That keeps the first fit after
        # an upload correct even though the client only learns whether error
        # columns exist from that fit's response.
        error_scale = as_float(data.get('error_scale', 1.0), 'error_scale')
        # The ω-T transform's measurement frequency in rad/s: the one a sweep
        # was measured at, or the one a master curve's temperature view is
        # drawn at.
        sweep_frequency = as_float(
            data.get('sweep_frequency', SWEEP_FREQUENCY_DEFAULT),
            'The measurement frequency')
        # Default to 'none', not a real model: an absent transform_method means
        # the caller did not ask for a ω-T transformation.
        shift_model = data.get('transform_method') or 'none'
        # The reference temperature. An emptied Tg box counts as blank under
        # 'BT', which then takes the tan δ peak; 'manual' and 'none' keep the
        # 400 for ''.
        Tg = data.get('Tg')
        if shift_model == 'BT' and Tg == '':
            Tg = None
        Tg = as_float_or_none(Tg, 'The reference temperature')

        Tg_estimate = data.get('Tg_estimate', False)

        # add manual shift factor upload
        shift_file_name = data.get('shift_file_name', None)
        # Display-only counterpart: a shift-factor file drawn as the
        # Experiment markers on the shift figure WITHOUT driving the ω-T
        # transform. shift_file_name cannot serve both purposes — supplying it
        # makes the transform apply the table — so a Booij–Thoone extract
        # passes the uploaded file here instead, to compare its shift factors
        # against the measured points.
        shift_reference_file = data.get('shift_reference_file', None)

        if not file_name:
            return jsonify({'message': 'No file name provided'}), 400

        if not check_file_exists(file_name):
            return jsonify({'message': f"File '{file_name}' not found"}), 404

        # type(), not isinstance(): a JSON true arrives as a bool, which is an
        # int equal to 1.
        if number_of_prony is not None and (
                number_of_prony not in range(1, 101)
                or type(number_of_prony) is not int):
            # Named for the widget the value comes from, not for the wire field:
            # this string is shown to the user in a snackbar.
            return jsonify({'message': 'The relaxation grid size must be between 1 and 100'}), 400

        if smoothness < 0:
            return jsonify({'message': 'The smoothness must be non-negative'}), 400

        # Zero would make the synthesized sigma |E*| * relative_error zero for
        # every row, dividing by zero in smooth_prony_fit's weighted design matrix.
        if relative_error <= 0:
            return jsonify({'message': 'The relative error must be positive'}), 400

        # Same guard as relative_error: zero would zero every supplied sigma,
        # negative would flip the weighted residuals.
        if error_scale <= 0:
            return jsonify({'message': 'The error scale must be positive'}), 400

        if not (math.isfinite(sweep_frequency) and sweep_frequency > 0):
            return jsonify({'message': 'The measurement frequency must be positive'}), 400

        if fit_settings not in [True, False]:
            return jsonify({'message': 'The fit settings must be either True or False'}), 400

        if shift_model not in ['BT', 'manual', 'none']:
            return jsonify({'message': (
                "The shift factor model must be one of 'BT', 'manual' or "
                "'none'. Shift factors from WLF or any other model can be "
                "uploaded as a shift-factor file of its a_T under 'manual'."
            )}), 400

        if shift_model == 'BT' and domain != 'temperature':
            return jsonify({'message': BT_FREQUENCY_DOMAIN_MESSAGE}), 400
        
        uploadData = upload_init(file_name, domain)
        if not uploadData:
            return jsonify({'message': f"File '{file_name}' is empty"}), 400

        if shift_file_name:
            if not check_file_exists(shift_file_name):
                return jsonify(
                    {'message': f"File '{shift_file_name}' not found"}), 404
            shiftData = upload_init(shift_file_name, 'shift')
        else:
            shiftData = None
        # Row-count alignment between uploadData and shiftData is verified
        # inside tts_temperature_to_frequency_V2, which raises ValueError → 400
        # if they differ.

        # When shiftData is present it already supplies the figure markers, so
        # the reference is redundant and skipped.
        if shift_reference_file and not shiftData:
            if not check_file_exists(shift_reference_file):
                return jsonify(
                    {'message': f"File '{shift_reference_file}' not found"}), 404
            shift_reference = upload_init(shift_reference_file, 'shift')
        else:
            shift_reference = None

        # Booij-Thoone needs only a reference: with no table driving the
        # transform a blank Tg takes the tan δ peak.
        if shift_model == 'BT':
            if shiftData:
                Tg_estimate = False
            elif Tg is None:
                Tg_estimate = True

        # A peak estimate hugging the edge of the measured range is suspect
        # (truncated transition, or an instrument artifact at the ramp's end),
        # so the estimate rides back with a warning the client can show.
        # Peak estimation is temperature-domain only: a master curve's tan δ
        # peaks sit at FREQUENCIES, and reading one off as a °C
        # value was a unit error that happened to draw plausible axes. This
        # 400 refuses it at the API.
        estimate_warnings = []
        if Tg_estimate and domain != 'temperature':
            return jsonify({'message': (
                'Tg cannot be estimated from a frequency-domain master '
                'curve — its tan δ peaks are frequencies, not '
                'temperatures. Enter the value directly.'
            )}), 400
        # The estimate overrides a supplied Tg; Tg is the tan δ peak.
        if Tg_estimate:
            try:
                Tg, warning = estimate_tg(uploadData["Temperature"],
                                          uploadData["E Storage"],
                                          uploadData["E Loss"])
            except ValueError:
                if shift_model != 'BT':
                    raise
                raise ValueError(
                    "The sweep has no tan δ peak to take as the Booij–Thoone "
                    "reference temperature. Type a reference temperature, or "
                    "use a shift-factor file instead."
                ) from None
            if warning:
                estimate_warnings.append(warning)

        # Assuming the update_line_chart function returns values in a specific order
        result = update_line_chart(uploadData, number_of_prony, smoothness,
                                   fit_settings, domain,
                                   relative_error=relative_error,
                                   error_scale=error_scale,
                                   shift_reference=shift_reference,
                                   Tg=Tg, shift_model=shift_model,
                                   shiftData=shiftData,
                                   sweep_frequency=sweep_frequency)

        # Unpacking values into a dictionary
        chart_data = {
            'complex_chart_placeholder': result[0],
            'complex_tand_chart_placeholder': result[1],
            'relaxation_chart_placeholder': result[2],
            'relaxation_spectrum_placeholder': result[3],
            'complex_temperature_chart_placeholder': result[4],
            'temperature_tand_chart_placeholder2': result[5],
            'mytable_placeholder': result[6],
            'shift_chart_placeholder': result[7],
            'shift_table_placeholder': result[8],
            'max_prony': result[9],
        }
        
        # Constructing the data dictionary
        shown_keys = [SHOWN_COLUMN.get(k, k) for k in uploadData]
        data = {
            "multi": True,
            "response": {
                "complex-chart": json.loads(chart_data['complex_chart_placeholder'].to_json()),
                "complex-tand-chart": json.loads(chart_data['complex_tand_chart_placeholder'].to_json()),
                "relaxation-chart": json.loads(chart_data['relaxation_chart_placeholder'].to_json()),
                "relaxation-spectrum-chart": json.loads(chart_data['relaxation_spectrum_placeholder'].to_json()),
                "complex-temp-chart": json.loads(chart_data['complex_temperature_chart_placeholder'].to_json()),
                "temp-tand-chart": json.loads(chart_data['temperature_tand_chart_placeholder2'].to_json()),
                "shift-chart": json.loads(chart_data['shift_chart_placeholder'].to_json()),
                "shift-table": chart_data['shift_table_placeholder'],
                "mytable": chart_data['mytable_placeholder'],
                "max_prony": chart_data['max_prony'],
                # The grid size the fit ran with; None on the preview.
                "number_of_prony": result.number_of_prony,
                # The fit's plateau BIC verdict; None on the preview.
                "plateau_indistinguishable": result.plateau_indistinguishable,
                # Emit upload-data as row-objects (one dict per row), matching
                # mytable's shape and the frontend "Uploaded Data" tab, whose
                # TableComponent derives columns from Object.keys(rows[0]).
                # uploadData is a dict of equal-length numpy arrays; transpose
                # the stacked columns to rows, then tolist() each row to get
                # JSON-native floats (stdlib json.dumps can't serialize ndarrays).
                # np.array needs a real sequence, hence tuple(...) over the view.
                # TODO: this echoes the ENTIRE upload back to the client (~3 MB
                # for a 41k-row broadband file), and the UI's watcher fan-out can
                # fire several such responses per user action. The table only
                # paginates client-side, so the client could instead render the
                # tab from the file it already uploaded (or a request flag could
                # gate this field off). Plot traces are already thinned in
                # update_line_chart; fix if broadband data becomes more common.
                "upload-data": [
                    dict(zip(shown_keys, row))
                    for row in zip(*(col.tolist() for col in uploadData.values()))
                ],
                "Tg": Tg,
                "warnings": estimate_warnings + result[10],
            }
        }
        end_time = datetime.datetime.now()
        latency = f"{((end_time - start_time)).total_seconds()} seconds"
       
        # Manually serialize JSON to ensure order is maintained
        json_data = json.dumps(data, indent=4)  # data is your dictionary

        # Create a Flask response
        response = Response(json_data, content_type='application/json; charset=utf-8', status=200)
        response.headers['startTime'] = start_time
        response.headers['endTime'] = end_time
        response.headers['latency'] = str(latency)
        response.headers['responseId'] = request_id

        return response
    except ValueError as ve:
        return jsonify({'message': str(ve)}), 400
    except Exception as e:
        # XXX: leaks internal error text to clients — raw exception messages
        # (including AssertionError contract-violation strings naming server-bug
        # details) reach the response body. Should log+correlate via request_id
        # and return a generic "Internal server error" message. Needs upstream
        # decision on logging infra before changing.
        return jsonify({'message': str(e)}), 500

