import { readFileSync } from 'node:fs';
import { defineConfig } from 'vite';

const licenses = '/*! Third-party licenses\n' + ['react', 'react-dom', 'scheduler']
  .map(name => readFileSync(`node_modules/${name}/LICENSE`, 'utf8')).join('\n') + '\n*/\n';

export default defineConfig({
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  plugins: [{
    name: 'retain-third-party-licenses',
    generateBundle(_options, bundle) {
      for (const output of Object.values(bundle)) {
        if (output.type === 'chunk') output.code = licenses + output.code;
      }
    },
  }],
  build: {
    outDir: '../src/enersyslab/viewer_assets', emptyOutDir: true,
    lib: { entry: 'src/main.tsx', name: 'EnerSysReplay', formats: ['iife'], fileName: () => 'replay.js' },
    // Bundle React as well: file:// playback must never fetch dependencies.
    sourcemap: false,
  },
});
