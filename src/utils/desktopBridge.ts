export interface WebViewBridge {
  postMessage: (msg: unknown) => void;
  addEventListener?: (type: 'message', listener: (ev: { data?: any }) => void) => void;
  removeEventListener?: (type: 'message', listener: (ev: { data?: any }) => void) => void;
}

export function getWebViewBridge(): WebViewBridge | undefined {
  return (window as unknown as { chrome?: { webview?: WebViewBridge } }).chrome?.webview;
}

export function hasDesktopBridge(): boolean {
  return Boolean(getWebViewBridge()?.postMessage);
}

export function postDesktopCommand(type: 'minimize-to-tray' | 'prepare-for-update'): void {
  getWebViewBridge()?.postMessage({ type });
}
