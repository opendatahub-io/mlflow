import { CopyIcon, useDesignSystemTheme } from '@databricks/design-system';
import { CodeSnippet } from '@databricks/web-shared/snippet';

import { CopyButton } from '../../../shared/building_blocks/CopyButton';
import { overlayButtonStyles } from '../../styles/registry-styles';

export type SnippetFormat = 'cli' | 'python';

export const CopyableSnippet = ({
  componentId,
  code,
  format,
  copyLabel,
  wrapLongLines,
}: {
  componentId: string;
  code: string;
  format: SnippetFormat;
  copyLabel: string;
  wrapLongLines?: boolean;
}) => {
  const { theme } = useDesignSystemTheme();
  return (
    <div css={{ position: 'relative' }}>
      <CopyButton
        componentId={componentId}
        showLabel={false}
        copyText={code}
        icon={<CopyIcon />}
        aria-label={copyLabel}
        css={overlayButtonStyles(theme)}
      />
      <CodeSnippet
        language={format === 'python' ? 'python' : 'bash'}
        theme={theme.isDarkMode ? 'duotoneDark' : 'light'}
        wrapLongLines={wrapLongLines}
        style={{
          padding: theme.spacing.sm,
          paddingRight: theme.spacing.xl + theme.spacing.sm,
          overflowWrap: wrapLongLines ? 'anywhere' : undefined,
        }}
      >
        {code}
      </CodeSnippet>
    </div>
  );
};
