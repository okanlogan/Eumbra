/**
 * Unified RCSB 3D coordinate & workbench structure extensions, native file-dialog filters,
 * HTML <input accept> strings, and drag-and-drop filename helpers (case-insensitive).
 */

export const RCSB_PDB_ASSEMBLY_EXTENSIONS = [
  ".pdb",
  ".ent",
  ".pdb1",
  ".pdb2",
  ".pdb3",
  ".pdb4",
  ".pdb5",
  ".pdb6",
  ".pdb7",
  ".pdb8",
  ".pdb9",
] as const;

export const RCSB_CIF_EXTENSIONS = [".cif", ".mmcif"] as const;
export const RCSB_BINARY_AND_XML_EXTENSIONS = [".bcif", ".xml"] as const;

export const RCSB_ANALYSIS_BASE_EXTENSIONS = [
  ...RCSB_PDB_ASSEMBLY_EXTENSIONS,
  ...RCSB_CIF_EXTENSIONS,
  ...RCSB_BINARY_AND_XML_EXTENSIONS,
] as const;

export const RCSB_ANALYSIS_GZ_EXTENSIONS = [
  ...RCSB_ANALYSIS_BASE_EXTENSIONS.map((ext) => `${ext}.gz`),
  ".gz",
] as const;

export const VIEWER_EXTRA_EXTENSIONS = [
  ".sdf",
  ".mol2",
  ".pdbqt",
  ".pqr",
  ".gro",
  ".xyz",
] as const;

export const ANALYSIS_ACCEPT_ATTR = [
  ...RCSB_ANALYSIS_BASE_EXTENSIONS,
  ...RCSB_ANALYSIS_GZ_EXTENSIONS,
].join(",");

export const WORKBENCH_ACCEPT_ATTR = [
  ...RCSB_ANALYSIS_BASE_EXTENSIONS,
  ...RCSB_ANALYSIS_GZ_EXTENSIONS,
  ...VIEWER_EXTRA_EXTENSIONS,
  ...VIEWER_EXTRA_EXTENSIONS.map((ext) => `${ext}.gz`),
  ".eumbra",
].join(",");

const NATIVE_ANALYSIS_GLOBS = [
  ...RCSB_ANALYSIS_BASE_EXTENSIONS,
  ...RCSB_ANALYSIS_BASE_EXTENSIONS.map((ext) => `${ext}.gz`),
  ".gz",
]
  .map((ext) => `*${ext}`)
  .join(";");

const NATIVE_WORKBENCH_GLOBS = [
  ...RCSB_ANALYSIS_BASE_EXTENSIONS,
  ...RCSB_ANALYSIS_BASE_EXTENSIONS.map((ext) => `${ext}.gz`),
  ".gz",
  ...VIEWER_EXTRA_EXTENSIONS,
  ...VIEWER_EXTRA_EXTENSIONS.map((ext) => `${ext}.gz`),
  ".eumbra",
]
  .map((ext) => `*${ext}`)
  .join(";");

/** Inputs accepted by the universal Batch Format Converter (each also as `.gz`). */
export const CONVERTER_INPUT_EXTENSIONS = [
  ...RCSB_ANALYSIS_BASE_EXTENSIONS,
  ".mol2",
  ".sdf",
  ".mol",
  ".pdbqt",
  ".pqr",
  ".gro",
  ".xyz",
] as const;

const NATIVE_CONVERTER_GLOBS = [
  ...CONVERTER_INPUT_EXTENSIONS,
  ...CONVERTER_INPUT_EXTENSIONS.map((ext) => `${ext}.gz`),
  ".gz",
]
  .map((ext) => `*${ext}`)
  .join(";");

/** Filter strings compatible with pywebview `parse_file_type` across WinForms / Cocoa / GTK / Qt. */
export const NATIVE_ANALYSIS_FILTERS = [
  `Structure Files (${NATIVE_ANALYSIS_GLOBS})`,
  "All Files (*.*)",
];

export const NATIVE_CONVERTER_FILTERS = [
  `Structure, Ligand & MD Files (${NATIVE_CONVERTER_GLOBS})`,
  "All Files (*.*)",
];

export const NATIVE_WORKBENCH_FILTERS = [
  `Structures and Sessions (${NATIVE_WORKBENCH_GLOBS})`,
  "All Files (*.*)",
];

export const BATCH_ARCHIVE_EXTENSIONS = [
  ".tar.gz",
  ".tgz",
  ".tar.bz2",
  ".tbz2",
  ".tar.xz",
  ".txz",
  ".tar",
  ".zip",
  ".7z",
  ".rar",
] as const;

export const ARCHIVE_ACCEPT_ATTR = [...BATCH_ARCHIVE_EXTENSIONS, ".gz"].join(",");

export const NATIVE_ARCHIVE_FILTERS = [
  `Compressed Archives (${BATCH_ARCHIVE_EXTENSIONS.map((ext) => `*${ext}`).join(";")})`,
  "All Files (*.*)",
];

export const SUPPORTED_ARCHIVES_TEXT =
  "Archives: .zip, .tar.gz, .tgz, .tar.bz2, .tbz2, .tar.xz, .txz, .tar, .7z, .rar";

const RE_ARCHIVE = /\.(?:tar\.gz|tar\.bz2|tar\.xz|tgz|tbz2|txz|tar|zip|7z|rar)$/i;
const RE_ANALYSIS_INNER = /\.(?:pdb\d*|ent|cif|mmcif|bcif|xml)$/i;
const RE_WORKBENCH_INNER = /\.(?:pdb\d*|ent|cif|mmcif|bcif|xml|sdf|mol2|pdbqt|pqr|gro|xyz)$/i;
const RE_STRIP_SUFFIX =
  /(?:\.(?:cif|mmcif|bcif|xml|pdb\d*|ent|sdf|mol2|pdbqt|pqr|gro|xyz))?(?:\.gz)?$/i;

export function isArchiveFilename(filename: string): boolean {
  return RE_ARCHIVE.test(filename.trim());
}

export function stripGzSuffix(filename: string): { inner: string; isGz: boolean } {
  const trimmed = filename.trim();
  // Never strip .gz from compound archives such as .tar.gz
  if (isArchiveFilename(trimmed)) {
    return { inner: trimmed, isGz: false };
  }
  if (/\.gz$/i.test(trimmed)) {
    return { inner: trimmed.slice(0, -3), isGz: true };
  }
  return { inner: trimmed, isGz: false };
}

export function isSupportedAnalysisFilename(filename: string): boolean {
  if (isArchiveFilename(filename)) return false;
  const { inner } = stripGzSuffix(filename);
  return RE_ANALYSIS_INNER.test(inner);
}

export function isSupportedWorkbenchFilename(filename: string): boolean {
  const trimmed = filename.trim();
  if (isArchiveFilename(trimmed)) return false;
  if (/\.eumbra$/i.test(trimmed)) return true;
  const { inner } = stripGzSuffix(trimmed);
  return RE_WORKBENCH_INNER.test(inner);
}

export const SUPPORTED_BATCH_FORMATS_TEXT =
  "Supports .pdb, .pdb1–.pdb9, .ent, .cif, .mmcif, .bcif, .xml, and .gz";

const OS_JUNK_NAMES = new Set([".ds_store", "thumbs.db", "desktop.ini"]);

export function filterBatchUploadFiles<T extends { name: string }>(
  files: T[],
  relativePaths?: string[]
): {
  validFiles: T[];
  validPaths: string[];
  ignoredNames: string[];
  error: string | null;
} {
  const paths =
    relativePaths && relativePaths.length === files.length
      ? relativePaths
      : files.map((f) => f.name);

  if (files.length === 1 && isArchiveFilename(files[0].name)) {
    return { validFiles: files, validPaths: paths, ignoredNames: [], error: null };
  }

  const validFiles: T[] = [];
  const validPaths: string[] = [];
  const ignoredNames: string[] = [];

  for (let i = 0; i < files.length; i += 1) {
    const f = files[i];
    const rel = paths[i] || f.name;
    const base = (rel.split(/[\\/]/).pop() || f.name).trim();
    const parts = rel.split(/[\\/]/);
    if (
      OS_JUNK_NAMES.has(base.toLowerCase()) ||
      base.startsWith(".") ||
      parts.some((p) => p === "__MACOSX" || p.startsWith("."))
    ) {
      continue;
    }
    if (isSupportedAnalysisFilename(f.name)) {
      validFiles.push(f);
      validPaths.push(rel);
    } else {
      ignoredNames.push(f.name);
    }
  }

  if (validFiles.length === 0) {
    const error =
      ignoredNames.length > 0
        ? `Selected file(s) (${ignoredNames.slice(0, 3).join(", ")}) do not contain supported 3D atomic coordinates. ${SUPPORTED_BATCH_FORMATS_TEXT}.`
        : `No supported 3D structure files found. ${SUPPORTED_BATCH_FORMATS_TEXT}.`;
    return { validFiles, validPaths, ignoredNames, error };
  }

  if (validFiles.length === 1) {
    return {
      validFiles,
      validPaths,
      ignoredNames,
      error: `Please select at least 2 structure files (Native and Model), a folder, or a compressed archive (found only '${validFiles[0].name}').`,
    };
  }

  return { validFiles, validPaths, ignoredNames, error: null };
}

export function stripStructureSuffix(filename: string): string {
  const base = filename.split(/[\\/]/).pop() || filename;
  return base.replace(RE_STRIP_SUFFIX, "");
}
