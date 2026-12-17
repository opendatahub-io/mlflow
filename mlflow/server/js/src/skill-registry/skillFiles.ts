import {
  buildRegistryFileTree,
  formatFileSize,
  type RegistryFile,
  type RegistryFileTreeNode,
} from '../common/utils/registryFiles';
import { SkillRegistryApi } from './api';
import type { SkillVersion } from './types';

export {
  formatFileSize,
  getCodeBlockLanguage,
  getPreviewLanguage,
  looksBinary,
  MAX_PREVIEW_BYTES,
} from '../common/utils/registryFiles';

const MLFLOW_ARTIFACTS_SCHEME = 'mlflow-artifacts:';
export const SKILL_MANIFEST_FILE = 'SKILL.md';
// Skills are small text trees (the server caps uploads at 25 MiB), so a cap only guards against odd content.
export const MAX_LISTED_SKILL_FILES = 500;
// Each directory costs one request, and a stored tree may hold thousands of (possibly empty) directories.
export const MAX_LISTED_SKILL_DIRECTORIES = 100;

export type SkillFile = RegistryFile;
export type SkillFileTreeNode = RegistryFileTreeNode<SkillFile>;

/**
 * Artifact path of a version whose content MLflow stores (`source_type="mlflow"`), relative to the
 * artifact root. Remote sources return undefined: the registry never fetches them.
 */
export const getSkillArtifactPath = (version: Pick<SkillVersion, 'source_type' | 'source' | 'subpath'>) => {
  if (version.source_type !== 'mlflow' || !version.source?.startsWith(MLFLOW_ARTIFACTS_SCHEME)) return undefined;
  const base = version.source.slice(MLFLOW_ARTIFACTS_SCHEME.length).replace(/^\/+|\/+$/g, '');
  const subpath = version.subpath?.replace(/^\/+|\/+$/g, '');
  return subpath ? `${base}/${subpath}` : base || undefined;
};

/**
 * Walks the stored tree one level at a time, listing the directories of a level in parallel, up to the file and
 * directory caps.
 */
export const listSkillFiles = async (rootPath: string) => {
  const files: SkillFile[] = [];
  let level = [''];
  let listed = 0;
  let truncated = false;
  while (level.length && !truncated) {
    const batch = level.slice(0, MAX_LISTED_SKILL_DIRECTORIES - listed);
    truncated = batch.length < level.length;
    listed += batch.length;
    const listings = await Promise.all(
      batch.map((directory) => SkillRegistryApi.listArtifacts(directory ? `${rootPath}/${directory}` : rootPath)),
    );
    const next: string[] = [];
    for (const [index, directory] of batch.entries()) {
      for (const entry of listings[index].files ?? []) {
        const path = directory ? `${directory}/${entry.path}` : entry.path;
        if (entry.is_dir) {
          next.push(path);
        } else if (files.length < MAX_LISTED_SKILL_FILES) {
          // The listing leaves out the size of an empty file.
          files.push({ path, size: entry.file_size ?? 0 });
        } else {
          truncated = true;
        }
      }
    }
    level = next;
  }
  return { files, truncated };
};

export const buildSkillFileTree = (files: SkillFile[]): SkillFileTreeNode[] =>
  buildRegistryFileTree(files, SKILL_MANIFEST_FILE);

/** A size limit, without a trailing ".0" (25 MB rather than 25.0 MB). */
export const formatSizeLimit = (bytes: number) =>
  bytes < 1024 * 1024 ? formatFileSize(bytes) : `${Number((bytes / (1024 * 1024)).toFixed(1))} MB`;
