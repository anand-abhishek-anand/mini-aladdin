const MIN_PASSWORD = 10

export const PASSWORD_HINT = `At least ${MIN_PASSWORD} characters. A few unrelated words make a strong, memorable passphrase.`

/** Checked here for a quick answer; the server checks again and has the last word. */
export function passwordProblem(password: string): string | null {
  return password.length < MIN_PASSWORD
    ? `Use at least ${MIN_PASSWORD} characters (this has ${password.length}).`
    : null
}
