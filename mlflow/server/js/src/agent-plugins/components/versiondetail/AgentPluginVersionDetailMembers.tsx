import type { ReactNode } from 'react';
import {
  Table,
  TableCell,
  TableHeader,
  TableRow,
  Tag,
  Typography,
  useDesignSystemTheme,
} from '@databricks/design-system';
import { FormattedMessage, FormattedNumber, useIntl } from 'react-intl';

import { Link } from '../../../common/utils/RoutingUtils';
import SkillRegistryRoutes from '../../../skill-registry/routes';
import {
  formatSkillIdentity,
  formatSkillStatusLabel,
  isPermissionDeniedError,
  parsePinnedSkillUri,
  STATUS_TAG_COLOR,
} from '../../../skill-registry/utils';
import type { AgentPluginVersion } from '../../types';
import { emptyValuePlaceholder } from '../const';
import { MCPStatus } from '@mlflow/mlflow/src/mcp-registry/types';
import { useSkillVersionQuery } from '@mlflow/mlflow/src/skill-registry/hooks/useSkillVersionsQuery';
import { formatStatusLabel, STATUS_TAG_COLOR as MCP_STATUS_TAG_COLOR } from '@mlflow/mlflow/src/mcp-registry/utils';

const memberLinkStyles = {
  // Override Du Bois typography's nested link colors, including hover and focus.
  '&&:any-link': { color: 'inherit' },
  '&:hover': { textDecoration: 'underline' },
  '&:focus-visible': { outline: '2px solid currentColor', outlineOffset: 1 },
};

const SkillMemberRow = ({ uri }: { uri: string }) => {
  const intl = useIntl();
  const pinned = parsePinnedSkillUri(uri);
  const { data: skill, error } = useSkillVersionQuery(pinned?.name ?? '', pinned?.organization, pinned?.version);

  if (isPermissionDeniedError(error)) return null;

  const status = error ? undefined : skill?.status;
  const label = pinned ? formatSkillIdentity(pinned.name, pinned.organization) : uri;

  return (
    <TableRow>
      <TableCell>
        <Tag color="indigo" componentId="mlflow.agent_plugin_registry.detail.members.skill_name">
          {pinned && skill && !error ? (
            <Link
              componentId="mlflow.agent_plugin_registry.detail.members.skill_link"
              to={SkillRegistryRoutes.getSkillDetailRoute(pinned.name, pinned.organization, pinned.version)}
              css={memberLinkStyles}
            >
              {label}
            </Link>
          ) : (
            label
          )}
        </Tag>
      </TableCell>
      <TableCell>{pinned?.version ?? emptyValuePlaceholder}</TableCell>
      <TableCell>
        {status ? (
          <Tag componentId="mlflow.agent_plugin_registry.detail.members.skill_status" color={STATUS_TAG_COLOR[status]}>
            {formatSkillStatusLabel(intl, status)}
          </Tag>
        ) : (
          emptyValuePlaceholder
        )}
      </TableCell>
    </TableRow>
  );
};

const MCPServerMemberRow = ({ name }: { name: string }) => {
  // Use useMCPAccessEndpointByIdQuery(member.endpoint_id) for metadata and the registry link once the route is available.
  const showSampleMetadata = process.env['NODE_ENV'] === 'development';
  const sampleStatus = MCPStatus.ACTIVE;

  return (
    <TableRow>
      <TableCell>
        <Tag color="teal" componentId="mlflow.agent_plugin_registry.detail.members.mcp_name">
          {name}
        </Tag>
      </TableCell>
      <TableCell>{showSampleMetadata ? '1.0.0' : emptyValuePlaceholder}</TableCell>
      <TableCell>
        {showSampleMetadata ? (
          <Tag
            componentId="mlflow.agent_plugin_registry.detail.members.mcp_status"
            color={MCP_STATUS_TAG_COLOR[sampleStatus]}
          >
            {formatStatusLabel(sampleStatus)}
          </Tag>
        ) : (
          emptyValuePlaceholder
        )}
      </TableCell>
    </TableRow>
  );
};

const MemberTable = ({
  headingId,
  title,
  color,
  emptyMessage,
  rows,
}: {
  headingId: string;
  title: ReactNode;
  color: 'indigo' | 'teal';
  emptyMessage: ReactNode;
  rows: ReactNode[];
}) => {
  const { theme } = useDesignSystemTheme();

  return (
    <section aria-labelledby={headingId}>
      <div css={{ display: 'flex', alignItems: 'center', gap: theme.spacing.xs, marginBottom: theme.spacing.xs }}>
        <Typography.Title id={headingId} level={4} withoutMargins>
          {title}
        </Typography.Title>
        <Tag color={color} componentId="mlflow.agent_plugin_registry.detail.members.count">
          <FormattedNumber value={rows.length} />
        </Tag>
      </div>
      {rows.length === 0 ? (
        <Typography.Text color="secondary">{emptyMessage}</Typography.Text>
      ) : (
        <Table size="small" noMinHeight>
          <TableRow isHeader>
            <TableHeader componentId="mlflow.agent_plugin_registry.detail.members.name_header">
              <FormattedMessage defaultMessage="Member" description="Agent Plugin member name column header" />
            </TableHeader>
            <TableHeader componentId="mlflow.agent_plugin_registry.detail.members.reference_header">
              <FormattedMessage
                defaultMessage="Pinned version"
                description="Agent Plugin member pinned version column header"
              />
            </TableHeader>
            <TableHeader componentId="mlflow.agent_plugin_registry.detail.members.status_header">
              <FormattedMessage defaultMessage="Status" description="Agent Plugin member status header" />
            </TableHeader>
          </TableRow>
          {rows}
        </Table>
      )}
    </section>
  );
};

const AgentPluginVersionDetailMembers = ({ version }: { version: AgentPluginVersion }) => (
  <>
    <MemberTable
      headingId="agent-plugin-skill-members-heading"
      color="indigo"
      title={<FormattedMessage defaultMessage="Skills" description="Agent Plugin version skill members heading" />}
      emptyMessage={
        <FormattedMessage defaultMessage="No skills in this version." description="Empty Agent Plugin skill members" />
      }
      rows={(version.skills ?? []).map((uri) => (
        <SkillMemberRow key={uri} uri={uri} />
      ))}
    />
    <MemberTable
      headingId="agent-plugin-mcp-members-heading"
      color="teal"
      title={<FormattedMessage defaultMessage="MCP servers" description="Agent Plugin version MCP members heading" />}
      emptyMessage={
        <FormattedMessage
          defaultMessage="No MCP servers in this version."
          description="Empty Agent Plugin MCP members"
        />
      }
      rows={Object.keys(version.mcp_servers ?? {}).map((name) => (
        <MCPServerMemberRow key={name} name={name} />
      ))}
    />
  </>
);

export default AgentPluginVersionDetailMembers;
