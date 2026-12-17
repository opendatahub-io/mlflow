import {
  Modal,
  SegmentedControlButton,
  SegmentedControlGroup,
  Tag,
  Typography,
  useDesignSystemTheme,
} from '@databricks/design-system';
import { useState } from 'react';
import { FormattedMessage, useIntl } from 'react-intl';
import { flexColumnGapStyles, flexRowWrapStyles } from '../../common/styles/registry-styles';
import { CopyableSnippet, type SnippetFormat } from '../../common/components/registry/CopyableSnippet';
import type { AgentPluginVersion } from '../types';
import {
  formatAgentPluginIdentity,
  formatAgentPluginStatusLabel,
  formatAgentPluginUri,
  STATUS_TAG_COLOR,
} from '../utils';

const COMPONENT_ID = 'mlflow.agent_plugin_registry.detail.use_modal';
const DESTINATION = './plugins';

const AgentPluginUseModal = ({
  target,
  onClose,
}: {
  target: Pick<AgentPluginVersion, 'name' | 'organization' | 'version' | 'status'>;
  onClose: () => void;
}) => {
  const { theme } = useDesignSystemTheme();
  const intl = useIntl();
  const [format, setFormat] = useState<SnippetFormat>('cli');
  const { name, organization, version, status } = target;
  const reference = formatAgentPluginUri(name, organization, { version });
  const snippet =
    format === 'cli'
      ? [`mlflow agent-plugins pull '${reference.replace(/'/g, "'\\''")}'`, `    --destination ${DESTINATION}`].join(
          ' \\\n',
        )
      : [
          'import mlflow.genai',
          '',
          'mlflow.genai.pull(',
          `    ${JSON.stringify(reference)},`,
          `    destination=${JSON.stringify(DESTINATION)},`,
          ')',
        ].join('\n');

  return (
    <Modal
      componentId={COMPONENT_ID}
      title={
        <FormattedMessage
          defaultMessage="Use {identity}"
          description="Title for the agent plugin use modal"
          values={{ identity: formatAgentPluginIdentity(name, organization) }}
        />
      }
      visible
      onCancel={onClose}
      footer={null}
      size="normal"
    >
      <div css={flexColumnGapStyles(theme, theme.spacing.md)}>
        <div css={flexRowWrapStyles(theme)}>
          <Typography.Text>
            <FormattedMessage
              defaultMessage="Pinned version: {version}"
              description="Pinned version shown in the agent plugin use modal"
              values={{ version }}
            />
          </Typography.Text>
          <Tag componentId={`${COMPONENT_ID}.version_status`} color={STATUS_TAG_COLOR[status]}>
            {formatAgentPluginStatusLabel(intl, status)}
          </Tag>
        </div>
        <div css={flexRowWrapStyles(theme)}>
          <SegmentedControlGroup
            name={`${COMPONENT_ID}.format`}
            componentId={`${COMPONENT_ID}.format`}
            value={format}
            onChange={(event) => setFormat(event.target.value as SnippetFormat)}
          >
            <SegmentedControlButton value="cli">
              <FormattedMessage defaultMessage="CLI" description="CLI format of the agent plugin pull instructions" />
            </SegmentedControlButton>
            <SegmentedControlButton value="python">
              <FormattedMessage
                defaultMessage="Python"
                description="Python format of the agent plugin pull instructions"
              />
            </SegmentedControlButton>
          </SegmentedControlGroup>
        </div>
        <CopyableSnippet
          componentId={`${COMPONENT_ID}.copy_snippet`}
          code={snippet}
          format={format}
          wrapLongLines
          copyLabel={intl.formatMessage({
            defaultMessage: 'Copy pull snippet',
            description: 'Accessible label for copying an agent plugin pull example',
          })}
        />
        <Typography.Text color="secondary">
          <FormattedMessage
            defaultMessage="Requires an MLflow build with agent plugin pull support."
            description="Prerequisite for running the agent plugin pull examples"
          />
        </Typography.Text>
      </div>
    </Modal>
  );
};

export default AgentPluginUseModal;
