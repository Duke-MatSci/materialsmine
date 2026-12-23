export interface AppHeaderInfo {
  icon: string;
  type: string;
  name: string;
  subtitle: string;
}

export interface HowtoState {
  appHeaderInfo: AppHeaderInfo;
}

export default {
  state(): HowtoState {
    return {
      appHeaderInfo: {
        icon: '',
        type: 'home',
        name: 'MaterialsMine',
        subtitle:
          'An open source repository for nanocomposite data (NanoMine), and mechanical metamaterials data (MetaMine)',
      },
    };
  },
};
