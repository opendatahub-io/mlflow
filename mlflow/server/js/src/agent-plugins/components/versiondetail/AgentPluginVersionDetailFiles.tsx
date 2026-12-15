import type { ReactNode } from 'react';
import { Typography } from '@databricks/design-system';
import { FormattedMessage, useIntl } from 'react-intl';

import { RegistryFileBrowser } from '../../../common/components/RegistryFileBrowser';
import { RegistryFileTextPreview } from '../../../common/components/RegistryFileTextPreview';
import { buildRegistryFileTree } from '../../../common/utils/registryFiles';
import { AgentPluginSourceType, type AgentPluginVersion } from '../../types';

const exampleFiles = buildRegistryFileTree([
  { path: 'README.md', content: '# Example plugin\n\nSample package for the Files tab.\n' },
  { path: 'config/defaults.json', content: '{\n  "mode": "example"\n}\n' },
  { path: 'config/other.json', content: '{\n  "mode": "example"\n}\n' },
  { path: 'config/more/more.json', content: '{\n  "mode": "example"\n}\n' },
  { path: 'skills/SKILL-1.md', content: '# Example skill\n\nSample skill for the Files tab.\n' },
]);

const AgentPluginVersionDetailFiles = ({
  version,
  sourceDetails,
}: {
  version: AgentPluginVersion;
  sourceDetails: ReactNode;
}) => {
  const intl = useIntl();
  if (version.source_type === AgentPluginSourceType.Assembled) {
    return (
      <Typography.Text color="secondary">
        <FormattedMessage
          defaultMessage="Assembled versions have no package files. See the Members tab for referenced skills and MCP servers."
          description="Agent Plugin Files tab for an assembled version"
        />
      </Typography.Text>
    );
  }
  if (
    version.source_type === AgentPluginSourceType.Git ||
    version.source_type === AgentPluginSourceType.OCI ||
    version.source_type === AgentPluginSourceType.Zip
  ) {
    return (
      <>
        <Typography.Text color="secondary">
          <FormattedMessage
            defaultMessage="Files from external sources aren't previewed here."
            description="Agent Plugin Files tab for an externally stored package"
          />
        </Typography.Text>
        {sourceDetails}
      </>
    );
  }
  // Stubs for now until backend is wired in
  if (version.source_type === AgentPluginSourceType.MLflow) {
    return (
      <RegistryFileBrowser
        nodes={exampleFiles}
        componentId="mlflow.agent_plugin_registry.detail.files.preview"
        renderPreview={({ path, content }) => (
          <RegistryFileTextPreview
            path={path}
            content={content}
            componentId="mlflow.agent_plugin_registry.detail.files.copy"
            copyLabel={intl.formatMessage({
              defaultMessage: 'Copy file contents',
              description: 'Accessible label for copying an Agent Plugin file preview',
            })}
          />
        )}
      />
    );
  }
  return (
    <Typography.Text color="secondary">
      <FormattedMessage
        defaultMessage="Package files aren't available to browse for this version."
        description="Agent Plugin Files tab when no browsable package listing is available"
      />
    </Typography.Text>
  );
};

export default AgentPluginVersionDetailFiles;
