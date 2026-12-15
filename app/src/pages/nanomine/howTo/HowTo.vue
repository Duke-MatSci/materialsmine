<template>
  <div class="section_teams">
    <div class="wrapper">
      <div class="howto_item" v-for="(video, idx) in videos" :key="idx">
        <div class="howto_item-header" @click="openVideo(video.url)">
          <span class="material-icons">smart_display</span>
          <h1 :title="video.title" class="visualize_header-h1">
            {{ video.title }}
          </h1>
        </div>
        <p class="u_margin-bottom-med">{{ video.text }}</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue';
import { useStore } from 'vuex';

defineOptions({
  name: 'HowTo',
});

const store = useStore();

const videos = [
  {
    title: 'Nanomine Visualization Gallery',
    text: 'This video tutorial is a short overview of the charts platform.',
    url: 'https://youtu.be/o2FA1yM85M8',
  },
  {
    title: 'Data Voyager',
    text: 'This narrated video tutorial gives an overview of Voyager 2, the data exploration and automated chart creation tool.',
    url: 'https://vimeo.com/199084718',
  },
  {
    title: 'Material Visualization',
    text: 'This narrated video tutorial gives an overview of Metamine Material Visualization.',
    url: 'https://drive.google.com/file/d/11sDYjqTxUdYSSs1nmFy-C9krEbe8xi3F/view?usp=sharing',
  },
];

const openVideo = (url: string) => {
  window.open(url, '_blank');
};

onMounted(() => {
  store.commit('setAppHeaderInfo', { icon: 'smart_display', name: 'How To' });
});
</script>
