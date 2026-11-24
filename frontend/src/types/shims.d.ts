export interface PyWebViewApi {
  open_files: (filters?: string[]) => Promise<string[]>;
  open_folder: () => Promise<string | null>;
  save_file: (defaultName?: string, filters?: string[]) => Promise<string | null>;
  open_plots_window?: (sid: string, tab?: string, cutoff?: number | null) => Promise<boolean>;
  close_current_window?: () => Promise<boolean>;
}

declare global {
  interface Window {
    pywebview?: {
      api?: PyWebViewApi;
    };
  }
}

export {};
