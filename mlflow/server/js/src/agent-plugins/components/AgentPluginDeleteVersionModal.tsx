import { FormattedMessage, useIntl } from 'react-intl';
import { ConfirmationModal } from '../../admin/ConfirmationModal';
import { useMutation } from '../../common/utils/reactQueryHooks';
import { AgentPluginApi } from '../api';
import type { AgentPluginMutationResponse, AgentPluginVersion } from '../types';
import { formatAgentPluginIdentity } from '../utils';

const AgentPluginDeleteVersionModal = ({
  target,
  onClose,
  onDeleted,
}: {
  target: Pick<AgentPluginVersion, 'name' | 'organization' | 'version'>;
  onClose: () => void;
  onDeleted: () => Promise<void>;
}) => {
  const intl = useIntl();
  const { name, organization, version } = target;
  const mutation = useMutation<AgentPluginMutationResponse, Error>({
    mutationFn: () => AgentPluginApi.deletePluginVersion(name, version, {}, organization),
    onSuccess: onDeleted,
  });

  return (
    <ConfirmationModal
      componentId="mlflow.agent_plugin_registry.detail.delete_version_modal"
      title={intl.formatMessage({
        defaultMessage: 'Delete version',
        description: 'Title for confirming deletion of an agent plugin version',
      })}
      okText={intl.formatMessage({
        defaultMessage: 'Delete',
        description: 'Confirm button for deleting an agent plugin version',
      })}
      cancelText={intl.formatMessage({
        defaultMessage: 'Cancel',
        description: 'Cancel button for deleting an agent plugin version',
      })}
      visible
      message={
        <FormattedMessage
          defaultMessage="Delete version {version} of {name}? The version will no longer resolve or appear in the registry, and aliases pointing to it will be removed. This action cannot be undone."
          description="Confirmation for soft-deleting an agent plugin version"
          values={{ name: formatAgentPluginIdentity(name, organization), version }}
        />
      }
      isLoading={mutation.isLoading}
      error={mutation.error?.message ?? null}
      onConfirm={() => mutation.mutate()}
      onCancel={onClose}
    />
  );
};

export default AgentPluginDeleteVersionModal;
