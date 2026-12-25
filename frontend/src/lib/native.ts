/**
 * Native OS dialog & child-window bridge via pywebview JsApi with safe browser fallbacks.
 */

export function isNativeDesktop(): boolean {
  return Boolean(window.pywebview?.api);
}

export async function nativeOpenFiles(filters?: string[]): Promise<string[] | null> {
  if (!window.pywebview?.api?.open_files) {
    return null;
  }
  const res = await window.pywebview.api.open_files(filters);
  return Array.isArray(res) ? res : [];
}

export async function nativeOpenFolder(): Promise<string | null> {
  if (!window.pywebview?.api?.open_folder) {
    return null;
  }
  return await window.pywebview.api.open_folder();
}

export async function nativeSaveFile(
  defaultName: string,
  filters?: string[]
): Promise<string | null | undefined> {
  if (!window.pywebview?.api?.save_file) {
    return undefined;
  }
  return await window.pywebview.api.save_file(defaultName, filters);
}

export async function nativeOpenPlotsWindow(
  sid: string,
  tab: string,
  cutoff?: number
): Promise<boolean> {
  if (!window.pywebview?.api?.open_plots_window) {
    return false;
  }
  const ok = await window.pywebview.api.open_plots_window(sid, tab, cutoff ?? null);
  return Boolean(ok);
}

export async function nativeOpenConsoleWindow(onTop = false, opacity?: number): Promise<boolean> {
  if (!window.pywebview?.api?.open_console_window) {
    return false;
  }
  const ok = await window.pywebview.api.open_console_window(Boolean(onTop), opacity ?? null);
  return Boolean(ok);
}

/** Native pop-out console window opacity (WinForms Form.Opacity). Null outside the desktop app. */
export async function nativeSetConsoleOpacity(opacity: number): Promise<number | null> {
  if (!window.pywebview?.api?.set_console_opacity) {
    return null;
  }
  const res = await window.pywebview.api.set_console_opacity(opacity);
  return typeof res === "number" ? res : null;
}

export async function nativeCloseConsoleWindow(): Promise<boolean> {
  if (!window.pywebview?.api?.close_console_window) {
    return false;
  }
  const ok = await window.pywebview.api.close_console_window();
  return Boolean(ok);
}

export async function nativeSetConsoleOnTop(enabled: boolean): Promise<boolean | null> {
  if (!window.pywebview?.api?.set_console_on_top) {
    return null;
  }
  const res = await window.pywebview.api.set_console_on_top(Boolean(enabled));
  return Boolean(res);
}

export async function nativeGetConsoleOnTop(): Promise<boolean | null> {
  if (!window.pywebview?.api?.get_console_on_top) {
    return null;
  }
  const res = await window.pywebview.api.get_console_on_top();
  return Boolean(res);
}

export async function nativeCloseCurrentWindow(): Promise<void> {
  if (window.pywebview?.api?.close_current_window) {
    await window.pywebview.api.close_current_window();
    return;
  }
  window.close();
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function triggerDataUrlDownload(dataUrl: string, filename: string): void {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}
