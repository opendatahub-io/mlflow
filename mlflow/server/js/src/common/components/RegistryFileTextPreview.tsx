import type { ReactNode } from 'react';
import { CopyIcon, useDesignSystemTheme } from '@databricks/design-system';
import { CodeSnippet, type CodeSnippetLanguage } from '@databricks/web-shared/snippet';

import { CopyButton } from '../../shared/building_blocks/CopyButton';
import { getPreviewLanguage } from '../utils/registryFiles';

export const FilePreviewFrame = ({ children }: { children: ReactNode }) => {
  const { theme } = useDesignSystemTheme();
  return (
    <div
      css={{
        maxHeight: '60vh',
        overflow: 'auto',
        display: 'flex',
        flexDirection: 'column',
        gap: theme.spacing.md,
        // The frame scrolls; its children keep their full height instead of shrinking to fit it.
        '& > *': { flexShrink: 0 },
      }}
    >
      {children}
    </div>
  );
};

export const FileTextSnippet = ({ language, children }: { language: CodeSnippetLanguage; children: string }) => {
  const { theme } = useDesignSystemTheme();
  return (
    <CodeSnippet
      language={language}
      theme={theme.isDarkMode ? 'duotoneDark' : 'light'}
      showLineNumbers
      wrapLongLines
      style={{
        padding: theme.spacing.sm,
        paddingRight: theme.spacing.xl + theme.spacing.sm,
        backgroundColor: theme.colors.backgroundSecondary,
        borderRadius: theme.borders.borderRadiusMd,
        fontSize: theme.typography.fontSizeSm,
        lineHeight: theme.typography.lineHeightSm,
        // Long lines wrap; the frame scrolls instead of the snippet.
        overflow: 'visible',
      }}
    >
      {children}
    </CodeSnippet>
  );
};

export const FileCopyOverlay = ({
  componentId,
  label,
  text,
  className,
  children,
}: {
  componentId: string;
  label: string;
  text: string;
  className?: string;
  children: ReactNode;
}) => {
  const { theme } = useDesignSystemTheme();
  return (
    <div css={{ position: 'relative' }} className={className}>
      <CopyButton
        componentId={componentId}
        showLabel={false}
        copyText={text}
        icon={<CopyIcon />}
        aria-label={label}
        css={{ position: 'absolute', top: theme.spacing.xs, right: theme.spacing.md, zIndex: 1 }}
      />
      {children}
    </div>
  );
};

export const RegistryFileTextPreview = ({
  path,
  content,
  componentId,
  copyLabel,
}: {
  path: string;
  content: string;
  componentId: string;
  copyLabel: string;
}) => (
  <FileCopyOverlay componentId={componentId} label={copyLabel} text={content}>
    <FilePreviewFrame>
      <FileTextSnippet language={getPreviewLanguage(path)}>{content}</FileTextSnippet>
    </FilePreviewFrame>
  </FileCopyOverlay>
);
