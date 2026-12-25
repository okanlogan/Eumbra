/** Minimal browser globals so 3Dmol can be imported by the Node self-tests. Import before "3dmol". */
const scope = globalThis as any;
if (typeof scope.window === "undefined") {
  scope.window = scope;
  scope.self = scope;
  scope.document = {
    readyState: "loading",
    currentScript: null,
    createElement: () => ({ getContext: () => null, style: {} }),
    getElementsByTagName: () => [],
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
}
export {};
