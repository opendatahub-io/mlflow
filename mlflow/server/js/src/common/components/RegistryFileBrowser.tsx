import { useState, type KeyboardEvent, type ReactNode } from 'react';
import {
  ChevronDownIcon,
  ChevronRightIcon,
  FileIcon,
  FolderIcon,
  FolderOpenIcon,
  Modal,
  Typography,
  useDesignSystemTheme,
} from '@databricks/design-system';

import { formatFileSize, type RegistryFile, type RegistryFileTreeNode } from '../utils/registryFiles';

const onActivate = (action: () => void) => (event: KeyboardEvent) => {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    action();
  }
};

const FileTree = <File extends RegistryFile>({
  nodes,
  activePath,
  featuredPath,
  onSelect,
}: {
  nodes: RegistryFileTreeNode<File>[];
  activePath?: string;
  featuredPath?: string;
  onSelect: (file: File) => void;
}) => {
  const { theme } = useDesignSystemTheme();
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const toggle = (path: string) =>
    setCollapsed((current) => {
      const next = new Set(current);
      if (!next.delete(path)) next.add(path);
      return next;
    });
  const rowStyles = (depth: number) => ({
    display: 'flex',
    alignItems: 'center',
    gap: theme.spacing.xs,
    paddingLeft: theme.spacing.sm + depth * theme.spacing.md,
    paddingRight: theme.spacing.sm,
    paddingBlock: 4,
    cursor: 'pointer',
    '&:hover': { backgroundColor: theme.colors.actionDefaultBackgroundHover },
  });
  const iconStyles = { flexShrink: 0, color: theme.colors.textSecondary };

  const renderNodes = (children: RegistryFileTreeNode<File>[], depth: number) =>
    children.map((node) => {
      const { file } = node;
      if (!file) {
        const expanded = !collapsed.has(node.path);
        return (
          <div key={`dir:${node.path}`}>
            <div
              role="button"
              tabIndex={0}
              aria-expanded={expanded}
              onClick={() => toggle(node.path)}
              onKeyDown={onActivate(() => toggle(node.path))}
              css={rowStyles(depth)}
            >
              {expanded ? <ChevronDownIcon css={iconStyles} /> : <ChevronRightIcon css={iconStyles} />}
              {expanded ? <FolderOpenIcon css={iconStyles} /> : <FolderIcon css={iconStyles} />}
              <Typography.Text size="sm">{node.name}</Typography.Text>
            </div>
            {expanded && renderNodes(node.children, depth + 1)}
          </div>
        );
      }
      return (
        <div
          key={`file:${node.path}`}
          role="button"
          tabIndex={0}
          onClick={() => onSelect(file)}
          onKeyDown={onActivate(() => onSelect(file))}
          css={{
            ...rowStyles(depth),
            // Files line up with folder names, past the chevron column.
            paddingLeft: theme.spacing.sm + depth * theme.spacing.md + theme.spacing.md,
            backgroundColor: activePath === file.path ? theme.colors.actionDefaultBackgroundPress : undefined,
          }}
        >
          <FileIcon css={iconStyles} />
          <Typography.Text
            size="sm"
            bold={file.path === featuredPath}
            css={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
          >
            {node.name}
          </Typography.Text>
          <Typography.Text color="secondary" size="sm" css={{ flexShrink: 0 }}>
            {formatFileSize(file.size)}
          </Typography.Text>
        </div>
      );
    });

  return <>{renderNodes(nodes, 0)}</>;
};

export const RegistryFileBrowser = <File extends RegistryFile>({
  nodes,
  featuredPath,
  componentId,
  renderPreview,
  footer,
}: {
  nodes: RegistryFileTreeNode<File>[];
  featuredPath?: string;
  componentId: string;
  renderPreview: (file: File) => ReactNode;
  footer?: ReactNode;
}) => {
  const { theme } = useDesignSystemTheme();
  const [selected, setSelected] = useState<File>();

  return (
    <div css={{ display: 'flex', flexDirection: 'column', gap: theme.spacing.xs, minWidth: 0 }}>
      <div
        css={{
          minWidth: 0,
          maxHeight: 420,
          overflow: 'auto',
          paddingBlock: theme.spacing.xs,
          border: `1px solid ${theme.colors.border}`,
          borderRadius: theme.borders.borderRadiusMd,
        }}
      >
        <FileTree nodes={nodes} activePath={selected?.path} featuredPath={featuredPath} onSelect={setSelected} />
      </div>
      {footer}
      <Modal
        componentId={componentId}
        title={selected?.path}
        visible={Boolean(selected)}
        onCancel={() => setSelected(undefined)}
        size="wide"
        footer={null}
      >
        {selected && renderPreview(selected)}
      </Modal>
    </div>
  );
};
