import {defineConfig} from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {environment: 'jsdom', include: ['tests/*.react.test.tsx'], maxWorkers: 1, minWorkers: 1, fileParallelism: false},
})
