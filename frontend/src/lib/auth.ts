/** Cognito auth via Amplify (an AWS library). In local mode there is no
 *  auth server: the dev API trusts a fixed local user, and the UI says so. */
import { Amplify } from "aws-amplify";
import {
  confirmSignUp, fetchAuthSession, getCurrentUser, resetPassword, confirmResetPassword,
  signIn, signOut, signUp,
} from "aws-amplify/auth";
import { cognitoUserPoolsTokenProvider } from "aws-amplify/auth/cognito";
import { sessionStorage as amplifySessionStorage } from "aws-amplify/utils";

export const LOCAL_MODE = import.meta.env.VITE_AUTH_MODE === "local";

if (!LOCAL_MODE) {
  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId: import.meta.env.VITE_USER_POOL_ID,
        userPoolClientId: import.meta.env.VITE_USER_POOL_CLIENT_ID,
        loginWith: { email: true },
      },
    },
  });
  // Tokens live for the browser tab only (not localStorage).
  cognitoUserPoolsTokenProvider.setKeyValueStorage(amplifySessionStorage);
}

export async function accessToken(): Promise<string | null> {
  if (LOCAL_MODE) return null;
  const s = await fetchAuthSession();
  return s.tokens?.accessToken?.toString() ?? null;
}

export async function currentUser(): Promise<string | null> {
  if (LOCAL_MODE) return "local-user";
  try {
    const u = await getCurrentUser();
    return u.signInDetails?.loginId ?? u.username;
  } catch {
    return null;
  }
}

export const auth = {
  signIn: (email: string, password: string) => signIn({ username: email, password }),
  signUp: (email: string, password: string) =>
    signUp({ username: email, password, options: { userAttributes: { email } } }),
  confirm: (email: string, code: string) => confirmSignUp({ username: email, confirmationCode: code }),
  forgot: (email: string) => resetPassword({ username: email }),
  reset: (email: string, code: string, password: string) =>
    confirmResetPassword({ username: email, confirmationCode: code, newPassword: password }),
  signOut: () => (LOCAL_MODE ? Promise.resolve() : signOut()),
};
