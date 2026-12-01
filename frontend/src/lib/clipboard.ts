/**
 * Copy text to the clipboard, falling back to a hidden-textarea trick when
 * the Clipboard API is unavailable. navigator.clipboard only exists in secure
 * contexts (HTTPS or localhost); deployments served over plain HTTP — e.g.
 * K8s via http://node-ip:port — have no clipboard API at all.
 */
export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch {
      // Permission denied etc. — fall through to the legacy path.
    }
  }
  const textarea = document.createElement('textarea');
  textarea.value = text;
  textarea.setAttribute('readonly', '');
  textarea.style.position = 'fixed';
  textarea.style.opacity = '0';
  document.body.appendChild(textarea);
  textarea.select();
  textarea.setSelectionRange(0, text.length);
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } finally {
    document.body.removeChild(textarea);
  }
  if (!ok) throw new Error('Copy command failed');
}
