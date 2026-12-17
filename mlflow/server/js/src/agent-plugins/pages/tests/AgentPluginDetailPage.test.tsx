import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DesignSystemProvider } from '@databricks/design-system';
import { rest } from 'msw';
import { IntlProvider } from 'react-intl';
import { getAjaxUrl } from '../../../common/utils/FetchUtils';
import { QueryClient, QueryClientProvider } from '../../../common/utils/reactQueryHooks';
import { testRoute, TestRouter } from '../../../common/utils/RoutingTestUtils';
import { setupServer } from '../../../common/utils/setup-msw';
import { SkillStatus, type SkillVersion } from '../../../skill-registry/types';
import { setActiveWorkspace } from '../../../workspaces/utils/WorkspaceUtils';
import {
  createMockAgentPlugin,
  createMockAgentPluginVersion,
  getMockedAgentPluginHandlers,
  mcpEndpointFixtures,
} from '../../test-utils';
import { AgentPluginStatus } from '../../types';
import AgentPluginDetailPage from '../AgentPluginDetailPage';

// Monaco does not render in jsdom.
jest.mock(
  '../../../experiment-tracking/pages/experiment-evaluation-datasets-v2/components/LazyJsonRecordEditor',
  () => ({
    LazyJsonRecordEditor: ({ ariaLabel, value, readOnly }: { ariaLabel: string; value: string; readOnly: boolean }) => (
      <textarea aria-label={ariaLabel} value={value} readOnly={readOnly} />
    ),
  }),
);

const plugin = createMockAgentPlugin({
  name: 'incident-response',
  organization: 'platform',
  description: 'Investigate incidents and prepare remediation reports.',
  latest_version: '10.2.0',
  source_type: 'git',
  tags: { team: 'reliability' },
  last_updated_by: 'registry-admin@example.com',
  aliases: [
    { alias: 'production', version: '10.2.0' },
    { alias: 'preview', version: '11.0.0-rc.1' },
    { alias: 'legacy', version: '2.9.0' },
  ],
});

const nextVersion = createMockAgentPluginVersion({
  name: plugin.name,
  organization: plugin.organization,
  version: '11.0.0-rc.1',
  status: AgentPluginStatus.DRAFT,
  aliases: ['preview'],
  source_type: 'git',
  source: 'https://github.com/acme/incident-plugins.git',
  ref: 'next',
  subpath: 'plugins/incident-response',
  created_by: 'charlie@example.com',
  tags: { release: 'candidate' },
  creation_timestamp: Date.UTC(2026, 10, 20, 12),
});
const minorDraftVersion = createMockAgentPluginVersion({
  name: plugin.name,
  organization: plugin.organization,
  version: '10.10.0',
  status: AgentPluginStatus.DRAFT,
  source_type: 'mlflow',
  source: 'mlflow-artifacts:/agent-plugins/incident-response/fixture',
  creation_timestamp: Date.UTC(2026, 10, 19, 12),
});
const latestVersion = createMockAgentPluginVersion({
  name: plugin.name,
  organization: plugin.organization,
  version: '10.2.0',
  plugin_json: {
    $schema: 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json',
    name: plugin.name,
    version: '10.2.0',
    author: { name: 'Site Reliability' },
    'x-release': { channel: 'production' },
  },
  status: AgentPluginStatus.ACTIVE,
  aliases: ['production'],
  source_type: 'git',
  source: 'https://github.com/acme/incident-plugins.git',
  ref: 'release/10.2',
  subpath: 'plugins/incident-response',
  created_by: 'alice@example.com',
  last_updated_by: 'release-manager@example.com',
  tags: { release: 'stable', owner: 'on-call' },
  skills: ['skills:/@platform/triage/2'],
  mcp_servers: {
    search: { endpoint_id: mcpEndpointFixtures.associated.endpoint_id },
    custom: { endpoint_id: mcpEndpointFixtures.unassociated.endpoint_id },
  },
  creation_timestamp: Date.UTC(2026, 10, 10, 12),
  last_updated_timestamp: Date.UTC(2026, 10, 12, 12),
});
const beta10Version = createMockAgentPluginVersion({
  name: plugin.name,
  organization: plugin.organization,
  version: '10.2.0-beta.10+build.7',
  status: AgentPluginStatus.DRAFT,
  source_type: 'git',
  source: 'https://github.com/acme/incident-plugins.git',
  ref: 'beta.10',
  tags: { release: 'beta' },
  creation_timestamp: Date.UTC(2026, 10, 5, 12),
});
const beta2Version = createMockAgentPluginVersion({
  name: plugin.name,
  organization: plugin.organization,
  version: '10.2.0-beta.2',
  status: AgentPluginStatus.DRAFT,
  creation_timestamp: Date.UTC(2026, 10, 1, 12),
});
const legacyVersion = createMockAgentPluginVersion({
  name: plugin.name,
  organization: plugin.organization,
  version: '2.9.0',
  status: AgentPluginStatus.DEPRECATED,
  status_reason: 'Replaced by version 10.2.0',
  aliases: ['legacy'],
  source_type: 'zip',
  source: 's3://private-plugins/incident-response-2.9.0.zip',
  created_by: 'bob@example.com',
  tags: { release: 'legacy', owner: 'operations' },
  creation_timestamp: Date.UTC(2026, 10, 21, 12),
});

const versionsBySemVer = [nextVersion, minorDraftVersion, latestVersion, beta10Version, beta2Version, legacyVersion];
const versions = versionsBySemVer.map((pluginVersion) => pluginVersion.version);
const versionsLabels = versions.map((version) => `Version ${version}`);
const selectableVersions = versionsBySemVer
  .filter(({ status }) => status !== AgentPluginStatus.DELETED)
  .map(({ version }) => version);
const versionsByCreationTime = [
  legacyVersion,
  nextVersion,
  minorDraftVersion,
  latestVersion,
  beta10Version,
  beta2Version,
];
const detailRoute = '/agent-plugins/@platform/incident-response';
const pluginEndpoint = 'ajax-api/3.0/mlflow/agent-plugins/@platform/incident-response';
const versionsEndpoint = `${pluginEndpoint}/versions`;

const getVersionLabels = () =>
  screen.getAllByRole('row').flatMap((row) => {
    const label = within(row).queryByText(/^Version /);
    return label ? [label.textContent] : [];
  });

const getSelectedVersionDetails = () => within(screen.getByRole('region', { name: /^Viewing version / }));

describe('AgentPluginDetailPage', () => {
  const server = setupServer(
    rest.get(getAjaxUrl(versionsEndpoint), (req, res, ctx) =>
      res(
        ctx.json({
          // Model server-side ordering without calling the production SemVer comparator.
          agent_plugin_versions: req.url.searchParams.getAll('order_by').includes('version DESC')
            ? versionsBySemVer
            : versionsByCreationTime,
          next_page_token: null,
        }),
      ),
    ),
    ...getMockedAgentPluginHandlers(plugin, versionsByCreationTime),
  );

  beforeEach(() => {
    setActiveWorkspace(null);
  });

  const renderPage = (initialEntry = detailRoute) => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <IntlProvider locale="en" timeZone="UTC">
        <DesignSystemProvider>
          <QueryClientProvider client={queryClient}>
            <TestRouter
              routes={[
                testRoute(<h1>Agent Plugins catalog</h1>, '/agent-plugins'),
                testRoute(<AgentPluginDetailPage />, '/agent-plugins/:organization/:agentPluginName'),
                testRoute(<AgentPluginDetailPage />, '/agent-plugins/:agentPluginKey'),
              ]}
              initialEntries={[initialEntry]}
            />
          </QueryClientProvider>
        </DesignSystemProvider>
      </IntlProvider>,
    );
  };

  it('shows the requested plugin name, organization, and parent description', async () => {
    renderPage();

    expect(await screen.findByRole('heading', { level: 2, name: '@platform/incident-response' })).toBeInTheDocument();
    expect(screen.getByText('Investigate incidents and prepare remediation reports.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Agent Plugins' })).toHaveAttribute('href', '/agent-plugins');
    expect(screen.queryByRole('heading', { name: 'pr-workflow' })).not.toBeInTheDocument();
  });

  describe('delete actions', () => {
    beforeEach(() => {
      server.use(
        rest.get(getAjaxUrl(versionsEndpoint), (_req, res, ctx) =>
          res(
            ctx.json({
              agent_plugin_versions: [{ ...latestVersion, skills: [], mcp_servers: {} }, beta10Version],
              next_page_token: null,
            }),
          ),
        ),
      );
    });

    it('deletes plugin only when plugin deletion is confirmed', async () => {
      const deletePluginRequest = jest.fn();
      server.use(
        rest.delete(getAjaxUrl(pluginEndpoint), (_req, res, ctx) => {
          deletePluginRequest();
          return res(ctx.json({}));
        }),
      );
      const user = userEvent.setup();
      renderPage();

      const openDelete = async () => {
        await user.click(await screen.findByRole('button', { name: 'More actions' }));
        await user.click(await screen.findByRole('menuitem', { name: 'Delete' }));
        return within(await screen.findByRole('dialog', { name: 'Delete agent plugin' }));
      };

      const dialog = await openDelete();
      await user.click(dialog.getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('dialog', { name: 'Delete agent plugin' })).not.toBeInTheDocument();
      expect(deletePluginRequest).not.toHaveBeenCalled();

      await user.click((await openDelete()).getByRole('button', { name: 'Delete' }));
      expect(await screen.findByRole('heading', { name: 'Agent Plugins catalog' })).toBeInTheDocument();
      expect(deletePluginRequest).toHaveBeenCalledTimes(1);
    });

    it('deletes plugin version with the selected version only when confirmed', async () => {
      const version = beta10Version.version;
      const deleteVersionRequest = jest.fn();
      server.use(
        rest.delete(getAjaxUrl(`${versionsEndpoint}/${encodeURIComponent(version)}`), (_req, res, ctx) => {
          deleteVersionRequest();
          return res(ctx.json({}));
        }),
      );
      const user = userEvent.setup();
      renderPage(`${detailRoute}?${new URLSearchParams({ version })}`);

      const openDelete = async () => {
        await user.click(await screen.findByRole('button', { name: 'Delete version' }));
        return within(await screen.findByRole('dialog', { name: 'Delete version' }));
      };

      const dialog = await openDelete();
      await user.click(dialog.getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('dialog', { name: 'Delete version' })).not.toBeInTheDocument();
      expect(deleteVersionRequest).not.toHaveBeenCalled();

      await user.click((await openDelete()).getByRole('button', { name: 'Delete' }));
      await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Delete version' })).not.toBeInTheDocument());
      expect(deleteVersionRequest).toHaveBeenCalledTimes(1);
    });
  });

  it('copies CLI and Python pull snippets pinned to the selected version', async () => {
    const user = userEvent.setup();
    renderPage(`${detailRoute}?version=${legacyVersion.version}`);

    await user.click(await screen.findByText(`Version ${beta10Version.version}`));
    await screen.findByRole('heading', { name: `Viewing version ${beta10Version.version}` });
    await user.click(screen.getByRole('button', { name: 'Use' }));

    const dialog = within(await screen.findByRole('dialog', { name: 'Use @platform/incident-response' }));
    const reference = 'agent-plugins:/@platform/incident-response/10.2.0-beta.10+build.7';
    expect(dialog.getByText(`Pinned version: ${beta10Version.version}`)).toBeInTheDocument();
    expect(dialog.getByText('Draft')).toBeInTheDocument();
    expect(dialog.getByRole('radio', { name: 'CLI' })).toBeChecked();
    await user.click(dialog.getByRole('button', { name: 'Copy pull snippet' }));
    expect(await navigator.clipboard.readText()).toBe(
      `mlflow agent-plugins pull '${reference}' \\\n    --destination ./plugins`,
    );

    await user.click(dialog.getByRole('radio', { name: 'Python' }));
    expect(dialog.getByRole('radio', { name: 'Python' })).toBeChecked();
    await user.click(dialog.getByRole('button', { name: 'Copy pull snippet' }));
    expect(await navigator.clipboard.readText()).toBe(
      `import mlflow.genai\n\nmlflow.genai.pull(\n    "${reference}",\n    destination="./plugins",\n)`,
    );

    await user.click(dialog.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog', { name: 'Use @platform/incident-response' })).not.toBeInTheDocument();
  });

  it.each([
    { status: 404, errorCode: 'RESOURCE_DOES_NOT_EXIST', title: 'Agent Plugin not found' },
    { status: 403, errorCode: 'PERMISSION_DENIED', title: 'Permission denied' },
  ])('shows the parent $status state without rendering version details', async ({ status, errorCode, title }) => {
    server.use(
      rest.get(getAjaxUrl(pluginEndpoint), (_req, res, ctx) =>
        res(ctx.status(status), ctx.json({ error_code: errorCode, message: 'Could not read the agent plugin' })),
      ),
    );
    renderPage();

    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /^Viewing version / })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('recovers from a failed parent request when Retry is clicked', async () => {
    server.use(
      rest.get(getAjaxUrl(pluginEndpoint), (_req, res, ctx) =>
        res.once(ctx.status(500), ctx.json({ error_code: 'INTERNAL_ERROR', message: 'Registry unavailable' })),
      ),
    );
    renderPage();

    expect(await screen.findByText('Failed to load agent plugin')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByRole('heading', { name: 'Viewing version 10.2.0' })).toBeInTheDocument();
    expect(screen.queryByText('Failed to load agent plugin')).not.toBeInTheDocument();
  });

  it('shows an empty version rail for a plugin in the default organization with no versions', async () => {
    const versionlessPlugin = createMockAgentPlugin({
      name: 'local-tools',
      organization: '',
      latest_version: null,
      status: null,
      aliases: [],
    });
    server.use(...getMockedAgentPluginHandlers(versionlessPlugin, []));
    renderPage('/agent-plugins/local-tools');

    expect(await screen.findByRole('heading', { level: 2, name: /^local-tools\b/ })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'No versions' })).toBeInTheDocument();
    expect(screen.getByText('No version to display.')).toBeInTheDocument();
    expect(screen.queryByRole('row', { selected: true })).not.toBeInTheDocument();
  });

  it('displays every available version exactly once, including drafts and deprecated versions', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });

    expect(getVersionLabels()).toHaveLength(6);
    // Labels array matches created mocks at top of file
    for (const label of versionsLabels) {
      expect(screen.getAllByText(label)).toHaveLength(1);
    }
    expect(
      within(screen.getByRole('row', { name: /^Version 11\.0\.0-rc\.1 / })).getByText('Draft'),
    ).toBeInTheDocument();
    expect(within(screen.getByRole('row', { name: /^Version 2\.9\.0 / })).getByText('Deprecated')).toBeInTheDocument();
  });

  it('orders versions by descending SemVer', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });

    expect(getVersionLabels()).toEqual(versionsLabels);
  });

  it('defaults to the first non-deleted version when latest is absent and keeps it selected during pagination', async () => {
    server.use(
      rest.get(getAjaxUrl(pluginEndpoint), (_req, res, ctx) =>
        res(ctx.json({ ...plugin, latest_version: null, status: null })),
      ),
      rest.get(getAjaxUrl(versionsEndpoint), (req, res, ctx) => {
        if (req.url.searchParams.get('page_token') === 'older-versions') {
          return res(ctx.json({ agent_plugin_versions: [beta10Version, legacyVersion], next_page_token: null }));
        }
        return res(
          ctx.json({
            agent_plugin_versions: [{ ...nextVersion, status: AgentPluginStatus.DELETED }, latestVersion],
            next_page_token: 'older-versions',
          }),
        );
      }),
    );

    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });
    expect(screen.queryByText('Version 2.9.0')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Load more versions' }));

    await screen.findByText('Version 2.9.0');
    expect(getVersionLabels()).toEqual(['Version 10.2.0', 'Version 10.2.0-beta.10+build.7', 'Version 2.9.0']);
    expect(within(screen.getByRole('row', { selected: true })).getByText('Version 10.2.0')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more versions' })).not.toBeInTheDocument();
  });

  it('selects the latest active version rather than a higher draft and marks only it as latest', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });

    const selectedRow = screen.getByRole('row', { selected: true });
    expect(within(selectedRow).getByText('Version 10.2.0')).toBeInTheDocument();
    expect(within(selectedRow).getByText('@ latest')).toBeInTheDocument();
    expect(
      within(screen.getByRole('row', { name: /^Version 11\.0\.0-rc\.1 / })).queryByText('@ latest'),
    ).not.toBeInTheDocument();
    expect(getVersionLabels()[0]).toBe('Version 11.0.0-rc.1');
  });

  it('shows metadata, source, aliases, and reference URIs for the selected version', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });
    const details = getSelectedVersionDetails();

    expect(details.getByText('Status:').nextElementSibling).toHaveTextContent('Active');
    expect(details.getByText('alice@example.com')).toBeInTheDocument();
    expect(details.getByText('11/10/2026, 12:00:00 PM')).toBeInTheDocument();
    expect(details.getByText('Packaged')).toBeInTheDocument();
    expect(details.getByText('Git')).toBeInTheDocument();
    expect(details.getByRole('link', { name: 'https://github.com/acme/incident-plugins.git' })).toHaveAttribute(
      'href',
      'https://github.com/acme/incident-plugins.git',
    );
    expect(details.getByText('Ref: release/10.2')).toBeInTheDocument();
    expect(details.getByText('Path: plugins/incident-response')).toBeInTheDocument();
    expect(details.getByTitle('production')).toBeInTheDocument();
    expect(details.getByText('@ latest')).toBeInTheDocument();
    expect(details.getByTitle('stable')).toBeInTheDocument();
    expect(details.getByTitle('on-call')).toBeInTheDocument();
    expect(details.getByText('agent-plugins:/@platform/incident-response/10.2.0')).toBeInTheDocument();
    expect(details.getByText('agent-plugins:/@platform/incident-response@production')).toBeInTheDocument();
    expect(details.queryByTitle('legacy')).not.toBeInTheDocument();
    expect(details.queryByText('bob@example.com')).not.toBeInTheDocument();
  });

  it('updates version details without changing the parent metadata', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });

    await userEvent.click(screen.getByText('Version 2.9.0'));
    await screen.findByRole('heading', { name: 'Viewing version 2.9.0' });
    const details = getSelectedVersionDetails();

    expect(within(screen.getByRole('row', { selected: true })).getByText('Version 2.9.0')).toBeInTheDocument();
    expect(details.getByText('Deprecated')).toBeInTheDocument();
    expect(details.getByText('Replaced by version 10.2.0')).toBeInTheDocument();
    expect(details.getByText('bob@example.com')).toBeInTheDocument();
    expect(details.getByText('ZIP archive')).toBeInTheDocument();
    expect(details.getByText('s3://private-plugins/incident-response-2.9.0.zip')).toBeInTheDocument();
    expect(details.getByTitle('operations')).toBeInTheDocument();
    expect(details.getByText(/^@\s*legacy$/)).toBeInTheDocument();
    expect(details.getByText('agent-plugins:/@platform/incident-response/2.9.0')).toBeInTheDocument();
    expect(details.getByText('agent-plugins:/@platform/incident-response@legacy')).toBeInTheDocument();
    expect(details.queryByText('Ref: release/10.2')).not.toBeInTheDocument();
    expect(details.queryByTitle('production')).not.toBeInTheDocument();
    expect(details.queryByText('@ latest')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: '@platform/incident-response' })).toBeInTheDocument();
    expect(screen.getByText('Investigate incidents and prepare remediation reports.')).toBeInTheDocument();
    expect(getVersionLabels()).toHaveLength(6);
  });

  it('shows source details for external files and no file tree for assembled versions', async () => {
    const user = userEvent.setup();
    renderPage();

    const openFiles = async () => {
      await user.click(await screen.findByRole('tab', { name: 'Files' }));
      return within(screen.getByRole('tabpanel', { name: 'Files' }));
    };
    const git = await openFiles();
    expect(git.getByRole('link', { name: latestVersion.source ?? '' })).toHaveAttribute('href', latestVersion.source);
    expect(git.getByText('Ref: release/10.2')).toBeInTheDocument();

    await user.click(screen.getByText('Version 2.9.0'));
    const archive = await openFiles();
    expect(archive.getByText('s3://private-plugins/incident-response-2.9.0.zip')).toBeInTheDocument();
    expect(archive.queryByRole('link')).not.toBeInTheDocument();

    await user.click(screen.getByText('Version 10.2.0-beta.2'));
    const assembled = await openFiles();
    expect(assembled.getByText(/Assembled versions have no package files/)).toBeInTheDocument();
    expect(assembled.queryByRole('button')).not.toBeInTheDocument();
  });

  it('opens a file preview from the MLflow package tree', async () => {
    const user = userEvent.setup();
    renderPage(`${detailRoute}?version=${minorDraftVersion.version}`);

    await user.click(await screen.findByRole('tab', { name: 'Files' }));
    const files = within(screen.getByRole('tabpanel', { name: 'Files' }));
    await user.click(files.getByRole('button', { name: 'README.md' }));

    const preview = within(await screen.findByRole('dialog', { name: 'README.md' }));
    expect(preview.getByText('Sample package for the Files tab.')).toBeInTheDocument();
  });

  it('shows and copies the complete manifest for the selected version', async () => {
    const user = userEvent.setup();
    renderPage();

    const openManifest = async () => {
      await user.click(await screen.findByRole('tab', { name: 'plugin.json' }));
      return screen.getByRole('tabpanel', { name: 'plugin.json' });
    };
    const panel = await openManifest();
    const json = JSON.stringify(latestVersion.plugin_json, null, 2);
    const editor = within(panel).getByRole('textbox', { name: 'Raw plugin.json' });
    expect(editor).toHaveAttribute('readonly');
    expect(editor).toHaveValue(json);
    await user.click(within(panel).getByRole('button', { name: 'Copy plugin.json' }));
    expect(await navigator.clipboard.readText()).toBe(json);

    await user.click(screen.getByText('Version 2.9.0'));
    expect(within(await openManifest()).getByRole('textbox', { name: 'Raw plugin.json' })).toHaveValue(
      JSON.stringify(legacyVersion.plugin_json, null, 2),
    );
  });

  it('shows members for the selected version and links to the pinned skill version', async () => {
    const skillVersion: SkillVersion = {
      name: 'triage',
      organization: 'platform',
      version: 2,
      source_type: 'git',
      source: latestVersion.source,
      ref: latestVersion.ref,
      subpath: 'plugins/incident-response/skills/triage',
      digest: null,
      status: SkillStatus.ACTIVE,
      aliases: [],
      tags: {},
      created_by: null,
      last_updated_by: null,
      creation_timestamp: null,
      last_updated_timestamp: null,
    };
    server.use(
      rest.get(getAjaxUrl('ajax-api/3.0/mlflow/skills/@platform/triage/versions/2'), (_req, res, ctx) =>
        res(ctx.json(skillVersion)),
      ),
    );
    renderPage();
    await userEvent.click(await screen.findByRole('tab', { name: 'Members' }));

    const skills = within(screen.getByRole('region', { name: 'Skills' }));
    expect(skills.getByText('1')).toBeInTheDocument();
    expect(await skills.findByRole('link', { name: '@platform/triage' })).toHaveAttribute(
      'href',
      '/skills/@platform/triage?version=2',
    );
    expect(skills.getByRole('cell', { name: '2' })).toBeInTheDocument();
    expect(skills.getByRole('cell', { name: 'Active' })).toBeInTheDocument();

    const mcp = within(screen.getByRole('region', { name: 'MCP servers' }));
    expect(mcp.getByText('2')).toBeInTheDocument();
    expect(mcp.getByRole('cell', { name: 'search' })).toBeInTheDocument();
    expect(mcp.getByRole('cell', { name: 'custom' })).toBeInTheDocument();
    expect(mcp.queryByRole('link')).not.toBeInTheDocument();
    expect(mcp.queryByText(mcpEndpointFixtures.associated.endpoint_id)).not.toBeInTheDocument();

    await userEvent.click(screen.getByText('Version 2.9.0'));

    const members = within(screen.getByRole('tabpanel', { name: 'Members' }));
    expect(members.getByText('No skills in this version.')).toBeInTheDocument();
    expect(members.getByText('No MCP servers in this version.')).toBeInTheDocument();
    expect(members.queryByRole('table')).not.toBeInTheDocument();
  });

  it('opens a pinned prerelease with build metadata even when it is not on the first page', async () => {
    server.use(
      rest.get(getAjaxUrl(versionsEndpoint), (_req, res, ctx) =>
        res(ctx.json({ agent_plugin_versions: [latestVersion], next_page_token: 'older-versions' })),
      ),
    );
    renderPage(`${detailRoute}?version=10.2.0-beta.10%2Bbuild.7`);

    await screen.findByRole('heading', { name: 'Viewing version 10.2.0-beta.10+build.7' });
    const details = getSelectedVersionDetails();
    expect(details.getByText('Ref: beta.10')).toBeInTheDocument();
    expect(screen.queryByRole('row', { selected: true })).not.toBeInTheDocument();
  });

  it('does not silently fall back to latest for an invalid explicit version', async () => {
    renderPage(`${detailRoute}?version=typo`);

    expect(await screen.findByText('This version is no longer available.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /^Viewing version / })).not.toBeInTheDocument();
  });

  it.each([
    { status: 404, errorCode: 'RESOURCE_DOES_NOT_EXIST', message: 'This version is no longer available.' },
    { status: 403, errorCode: 'PERMISSION_DENIED', message: 'You do not have permission to view this version.' },
  ])('does not fall back to latest when the pinned version returns $status', async ({ status, errorCode, message }) => {
    const pinnedVersion = '9.0.0';
    server.use(
      rest.get(getAjaxUrl(`${versionsEndpoint}/${pinnedVersion}`), (_req, res, ctx) =>
        res(
          ctx.status(status),
          ctx.json({ error_code: errorCode, message: 'Could not read the agent plugin version' }),
        ),
      ),
    );
    renderPage(`${detailRoute}?version=${pinnedVersion}`);

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: '@platform/incident-response' })).toBeInTheDocument();
    expect(screen.getByText('Version 10.2.0')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /^Viewing version / })).not.toBeInTheDocument();
  });

  it.each(selectableVersions)('allows selecting version %s from the full version list', async (version) => {
    renderPage();
    await screen.findByRole('heading', { name: 'Viewing version 10.2.0' });

    await userEvent.click(screen.getByText(`Version ${version}`));

    await screen.findByRole('heading', { name: `Viewing version ${version}` });
    expect(within(screen.getByRole('row', { selected: true })).getByText(`Version ${version}`)).toBeInTheDocument();
    expect(
      getSelectedVersionDetails().getByText(`agent-plugins:/@platform/incident-response/${version}`),
    ).toBeInTheDocument();
    expect(getVersionLabels()).toHaveLength(6);
  });
});
