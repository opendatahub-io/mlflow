import type { CodeSnippetLanguage } from '@databricks/web-shared/snippet';

export const MAX_PREVIEW_BYTES = 512 * 1024;

export interface RegistryFile {
  /** Path relative to the package root, with forward slashes. */
  path: string;
  size?: number;
}

export interface RegistryFileTreeNode<File extends RegistryFile> {
  name: string;
  path: string;
  file?: File;
  children: RegistryFileTreeNode<File>[];
}

export const buildRegistryFileTree = <File extends RegistryFile>(files: File[], featuredPath?: string) => {
  const root: RegistryFileTreeNode<File> = { name: '', path: '', children: [] };
  for (const file of files) {
    const segments = file.path.split('/').filter(Boolean);
    let parent = root;
    segments.forEach((segment, index) => {
      const isLeaf = index === segments.length - 1;
      const path = segments.slice(0, index + 1).join('/');
      let node = parent.children.find((child) => child.name === segment && Boolean(child.file) === isLeaf);
      if (!node) {
        node = { name: segment, path, children: [] };
        parent.children.push(node);
      }
      if (isLeaf) node.file = file;
      parent = node;
    });
  }
  const isFeatured = (node: RegistryFileTreeNode<File>) => Boolean(node.file && node.path === featuredPath);
  const compareNodes = (left: RegistryFileTreeNode<File>, right: RegistryFileTreeNode<File>) =>
    Number(isFeatured(right)) - Number(isFeatured(left)) ||
    Number(Boolean(right.file)) - Number(Boolean(left.file)) ||
    left.name.localeCompare(right.name);
  const sortTree = (nodes: RegistryFileTreeNode<File>[]): RegistryFileTreeNode<File>[] =>
    nodes.map((node) => ({ ...node, children: sortTree(node.children) })).sort(compareNodes);
  return sortTree(root.children);
};

const PREVIEW_LANGUAGES = new Map<string, CodeSnippetLanguage>([
  ['py', 'python'],
  ['js', 'javascript'],
  ['mjs', 'javascript'],
  ['cjs', 'javascript'],
  ['jsx', 'javascript'],
  ['ts', 'javascript'],
  ['tsx', 'javascript'],
  ['json', 'json'],
  ['yaml', 'yaml'],
  ['yml', 'yaml'],
  ['sql', 'sql'],
  ['go', 'go'],
  ['java', 'java'],
]);

export const getPreviewLanguage = (path: string): CodeSnippetLanguage => {
  const extension = path.includes('.') ? path.slice(path.lastIndexOf('.') + 1).toLowerCase() : '';
  return PREVIEW_LANGUAGES.get(extension) ?? 'text';
};

const CODE_SNIPPET_LANGUAGES = new Set<string>(PREVIEW_LANGUAGES.values());

export const getCodeBlockLanguage = (language?: string): CodeSnippetLanguage => {
  const name = language?.toLowerCase() ?? '';
  return PREVIEW_LANGUAGES.get(name) ?? (CODE_SNIPPET_LANGUAGES.has(name) ? (name as CodeSnippetLanguage) : 'text');
};

export const formatFileSize = (bytes?: number) => {
  if (bytes == null) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

// A NUL character is a strong signal that a decoded file isn't text.
export const looksBinary = (text: string) => text.includes('\u0000');
