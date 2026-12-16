import { FormattedMessage, useIntl } from 'react-intl';
import { ConfirmationModal } from '../../admin/ConfirmationModal';
import { useMutation } from '../../common/utils/reactQueryHooks';
import { AgentPluginApi } from '../api';
import type { AgentPlugin, AgentPluginMutationResponse } from '../types';
import { formatAgentPluginIdentity } from '../utils';

const AgentPluginDeleteModal = ({
  plugin,
  onClose,
  onDeleted,
}: {
  plugin: Pick<AgentPlugin, 'name' | 'organization'>;
  onClose: () => void;
  onDeleted: () => void;
}) => {
  const intl = useIntl();
  const mutation = useMutation<AgentPluginMutationResponse, Error>({
    mutationFn: () => AgentPluginApi.deletePlugin(plugin.name, {}, plugin.organization),
    onSuccess: onDeleted,
  });

  return (
    <ConfirmationModal
      componentId="mlflow.agent_plugin_registry.detail.delete_plugin_modal"
      title={intl.formatMessage({
        defaultMessage: 'Delete agent plugin',
        description: 'Title for confirming deletion of an agent plugin',
      })}
      okText={intl.formatMessage({
        defaultMessage: 'Delete',
        description: 'Confirm button for deleting an agent plugin',
      })}
      cancelText={intl.formatMessage({
        defaultMessage: 'Cancel',
        description: 'Cancel button for deleting an agent plugin',
      })}
      visible
      message={
        <FormattedMessage
          defaultMessage="Are you sure you want to delete {name} and all of its versions? This action cannot be undone."
          description="Confirmation for deleting an agent plugin and its versions"
          values={{ name: formatAgentPluginIdentity(plugin.name, plugin.organization) }}
        />
      }
      isLoading={mutation.isLoading}
      error={mutation.error?.message ?? null}
      onConfirm={() => mutation.mutate()}
      onCancel={onClose}
    />
  );
};

export default AgentPluginDeleteModal;
