<template>
  <div :id="id"></div>
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, getCurrentInstance } from 'vue';
import { useStore } from 'vuex';
import YASGUI from '@triply/yasgui';

defineOptions({
  name: 'yasgui',
});

interface Props {
  id?: string;
}

const props = withDefaults(defineProps<Props>(), {
  id: 'YASGUI',
});

const store = useStore();
const instance = getCurrentInstance();
const yasgui = ref<any>(null);
const observer = ref<MutationObserver | null>(null);
const EVENT_HANDLER_ATTRS = /^on\w+/i;

const SAFE_ENDPOINT = '/api/knowledge/sparql?isNew="true"';
const BLOCKED_PARAMS = ['endpoint', 'requestMethod', 'headers'];

function stripDangerousParams() {
  const url = new URL(window.location.href);
  let changed = false;
  for (const param of BLOCKED_PARAMS) {
    if (url.searchParams.has(param)) {
      url.searchParams.delete(param);
      changed = true;
    }
  }
  if (url.hash) {
    const hashParams = new URLSearchParams(url.hash.slice(1));
    let hashChanged = false;
    for (const param of BLOCKED_PARAMS) {
      if (hashParams.has(param)) {
        hashParams.delete(param);
        hashChanged = true;
      }
    }
    if (hashChanged) {
      const remaining = hashParams.toString();
      url.hash = remaining ? '#' + remaining : '';
      changed = true;
    }
  }
  if (changed) {
    window.history.replaceState(null, '', url.toString());
  }
}

function sanitizeYasrOutput(container: Element) {
  const elements = container.querySelectorAll('*');
  elements.forEach((el) => {
    const attrs = Array.from(el.attributes);
    for (const attr of attrs) {
      if (EVENT_HANDLER_ATTRS.test(attr.name)) {
        el.removeAttribute(attr.name);
      }
    }
    if (el.tagName === 'A') {
      const href = el.getAttribute('href') || '';
      if (
        href.includes("'") ||
        href.includes('"') ||
        href.includes('<') ||
        /^javascript:/i.test(href)
      ) {
        el.setAttribute('href', '#');
        el.textContent = href;
      }
    }
  });
}

onMounted(() => {
  stripDangerousParams();

  const token = store.getters['auth/token'];
  const el = instance?.proxy?.$el;

  yasgui.value = new YASGUI(el, {
    requestConfig: {
      endpoint: SAFE_ENDPOINT,
      headers: () => ({
        authorization: 'Bearer ' + token,
      }),
    },
    copyEndpointOnNewTab: false,
  });

  // Re-lock the endpoint after YASGUI init in case URL params were applied
  const tab = yasgui.value.getTab();
  if (tab) {
    const persistedConfig = tab.getPersistedJson();
    if (persistedConfig?.requestConfig?.endpoint !== SAFE_ENDPOINT) {
      persistedConfig.requestConfig.endpoint = SAFE_ENDPOINT;
    }
    if (
      persistedConfig?.requestConfig?.headers &&
      typeof persistedConfig.requestConfig.headers !== 'function'
    ) {
      delete persistedConfig.requestConfig.headers;
    }
  }

  // Sanitize YASR table output to prevent XSS from URI bindings [835]
  observer.value = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === 'childList') {
        const target = mutation.target as Element;
        const yasrContainer = target.closest?.('.yasr') || target.querySelector?.('.yasr');
        if (yasrContainer) {
          sanitizeYasrOutput(yasrContainer);
        }
      }
    }
  });
  observer.value.observe(el, { childList: true, subtree: true });
});

onBeforeUnmount(() => {
  observer.value?.disconnect();
});
</script>

<style css src="@triply/yasgui/build/yasgui.min.css"></style>

<style css>
.yasgui .endpointText {
  display: none !important;
}
.yasgui .autocompleteWrapper,
.yasgui .controlbar {
  visibility: hidden !important;
  display: none !important;
}
.yasqe .CodeMirror {
  border: 1px solid #afe3f1 !important;
}
.CodeMirror-gutters {
  border-right: 1px solid #afe3f1 !important;
  background-color: #f7f7f7;
  white-space: nowrap;
}
.yasgui > .tabsList > .tab > a {
  font-weight: 300;
  color: #08233c !important;
}
.yasgui .tabsList .tab:hover > a,
.yasgui .tabsList .tab.active > a {
  text-decoration: none;
  color: #0e5f76 !important;
  border: none !important;
  border-bottom: 2px solid #afe3f1 !important;
}
.yasgui > .tabsList > .tab > a > div.closeTab {
  color: #08233c !important;
  opacity: 0.7 !important;
}
.yasgui > .tabsList > .tab.active > a > div.closeTab {
  color: #08233c !important;
  opacity: 1 !important;
}
</style>
