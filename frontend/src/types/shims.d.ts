export interface PyWebViewApi {
  open_files: (filters?: string[]) => Promise<string[]>;
  open_folder: () => Promise<string | null>;
  save_file: (defaultName?: string, filters?: string[]) => Promise<string | null>;
  open_plots_window?: (sid: string, tab?: string, cutoff?: number | null) => Promise<boolean>;
  open_console_window?: (onTop?: boolean, opacity?: number | null) => Promise<boolean>;
  close_console_window?: () => Promise<boolean>;
  set_console_on_top?: (enabled: boolean) => Promise<boolean>;
  get_console_on_top?: () => Promise<boolean>;
  set_console_opacity?: (opacity: number) => Promise<number>;
  get_console_opacity?: () => Promise<number>;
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
