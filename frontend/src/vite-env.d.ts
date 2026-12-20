/// <reference types="vite/client" />
interface ImportMetaEnv {
  readonly VITE_AUTH_MODE?: "local" | "cognito";
  readonly VITE_USER_POOL_ID: string;
  readonly VITE_USER_POOL_CLIENT_ID: string;
  readonly VITE_LOCAL_BANNER?: string;
  readonly VITE_SAMPLE_TAG?: string;
}
