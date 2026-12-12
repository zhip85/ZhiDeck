import config from '/app/vite.config.ts'

export default {
  ...config,
  server: {
    ...config.server,
    headers: { 'X-ZhiDeck-Demo-Target': process.env.TOA_DEMO_TARGET },
  },
}
