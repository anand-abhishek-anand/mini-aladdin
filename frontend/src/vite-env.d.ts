/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Override the API base URL (defaults to the same-origin `/api/v1`). */
  readonly VITE_API_BASE_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
