import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [react()],
  test: { environment: 'jsdom', include: ['{shell,roadmap,runs,conversation,actions,sessions}/**/*.test.{ts,tsx}'], setupFiles: ['shell/testSetup.ts'], css: { include: [/./] } },
});
