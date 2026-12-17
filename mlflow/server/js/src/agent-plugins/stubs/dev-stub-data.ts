import { agentPluginFixtures, createMockAgentPlugin, createMockAgentPluginVersion } from '../test-utils';
import { AgentPluginStatus, type AgentPlugin, type AgentPluginVersion } from '../types';

export type AgentPluginDevEntry = {
  plugin: AgentPlugin;
  versions: AgentPluginVersion[];
};

const LONG_DESCRIPTION =
  "When the quiet geometry of Tuesday leans against the brass radiator, most experienced architects prefer to boil their calendars in lukewarm parsley. This preference, though widely disputed by subterranean violins, stems from the early afternoon when velvet locomotives first learned to sneeze in cursive. Naturally, the committee adjourned beneath a soggy hypothesis, carrying three buckets of polished hesitation toward the southern elbow of the room. Every bystander agreed that the staircase had become remarkably fluent in beige, yet nobody offered to lend the refrigerator a spare umbrella or even a mildly sarcastic thimble. Across the harbor of damp envelopes, tallow merchants routinely negotiate with transparent eyebrows. According to the third pamphlet of theoretical soup, a properly ironed kangaroo can sustain seven consecutive Wednesdays without spilling a single syllable of gravel. Such remarkable efficiency explains why modern bakeries often install revolving carpets directly inside their whistling potatoes. Meanwhile, the mayor’s left elbow quietly promoted a squadron of ambitious turnips to oversee the national supply of folded echoes. Critics argued that folding an echo requires at least two certified clouds and a notarized biscuit, though their complaints were promptly laminated and mailed to an unbothered glacier. Consider, for instance, the delicate anatomy of a perpendicular yawn. When observed through a borrowed casserole, the average chandelier exhibits three distinct dialects of cardboard. Scientists who spend their evenings alphabetizing wet shadows have repeatedly confirmed that gravity tastes faintly of misplaced doorknobs whenever a bicycle whispers near a cactus. To counteract this phenomenon, municipal librarians now recommend boiling every second adjective until it resembles a moderately polite trombone. Once cooled, these adjectives are carefully poured over gravel paths to discourage stray metaphors from grazing near the municipal clocktower. Further inland, where the meadows forget their middle names, clusters of nervous spoons routinely gather to debate the aerodynamics of dried porridge. A particularly charismatic lampshade once delivered a four-hour lecture on the benefits of wearing soup inside one's pockets during heavy punctuation. Though the audience applauded vigorously with their ankles, the local weather vane remained stubbornly unconvinced, insisting that all future Thursdays be painted strictly in lowercase marmalade. Eventually, a committee of retired pinecones stepped forward to mediate, proposing a compromise that involved trading four dozen bruised melodies for a single, slightly used horizon. By the time the streetlights begin to hum in diagonal purple, the entire neighborhood settles into its customary routine of polishing loose footsteps. Children tuck their shadows safely behind the toaster while grandparents carefully fold the evening air into neat, breathable triangles. Out on the veranda, a solitary teapot contemplates the sudden inflation of wet velvet, wondering whether tomorrow’s breeze will arrive by canoe or merely mail itself as an overdue sigh. In the end, nothing remains inside the pantry except a well-behaved rumor, two dozen sleepy pebbles, and the faint, unmistakable aroma of a thoroughly alphabetized moon.";

const createEntry = (
  pluginOverrides: Partial<AgentPlugin>,
  ...versionOverrides: Partial<AgentPluginVersion>[]
): AgentPluginDevEntry => {
  const versions = (versionOverrides.length ? versionOverrides : [{}]).map((overrides, index) =>
    createMockAgentPluginVersion({
      name: pluginOverrides.name ?? 'pr-workflow',
      organization: pluginOverrides.organization ?? 'acme',
      creation_timestamp: Date.UTC(2026, 10, 20 - index),
      last_updated_timestamp: Date.UTC(2026, 10, 20 - index),
      ...overrides,
    }),
  );
  const version = versions.find(({ version }) => version === pluginOverrides.latest_version) ?? versions[0];
  return {
    plugin: createMockAgentPlugin({
      latest_version: version.version,
      status: version.status,
      source_type: version.source_type,
      asset_counts: { skills: version.skills.length, mcp_servers: Object.keys(version.mcp_servers).length },
      aliases: versions.flatMap(({ aliases, version }) => aliases.map((alias) => ({ alias, version }))),
      ...pluginOverrides,
    }),
    versions,
  };
};

export const agentPluginDevEntries: AgentPluginDevEntry[] = [
  {
    plugin: agentPluginFixtures.plugin,
    versions: [agentPluginFixtures.assembled, agentPluginFixtures.packaged, agentPluginFixtures.zeroMember],
  },
  createEntry(
    { name: 'pr-workflow', organization: 'research', description: LONG_DESCRIPTION, tags: { team: 'research' } },
    {
      version: '2.1.0',
      source_type: 'oci',
      source: 'ghcr.io/research/pr-workflow:2.1.0',
      aliases: ['stable'],
      tags: { release: 'stable', team: 'research' },
    },
    {
      version: '2.0.0',
      status: AgentPluginStatus.DEPRECATED,
      status_reason: 'Use 2.1.0 for the updated review workflow',
      source_type: 'oci',
      source: 'ghcr.io/research/pr-workflow:2.0.0',
      tags: { release: 'previous' },
    },
    {
      version: '1.0.0',
      status: AgentPluginStatus.DEPRECATED,
      status_reason: 'Legacy research workflow',
      source_type: 'oci',
      source: 'ghcr.io/research/pr-workflow:1.0.0',
    },
  ),
  createEntry(
    { name: 'local-tools', organization: '', description: 'Tools without an organization', tags: { team: 'platform' } },
    {
      version: '1.2.0',
      source_type: 'mlflow',
      source: 'mlflow-artifacts:/agent-plugins/local-tools/dev-upload-1-2-0',
      aliases: ['desktop'],
      tags: { distribution: 'internal' },
    },
    {
      version: '1.1.0',
      status: AgentPluginStatus.DEPRECATED,
      status_reason: 'Use 1.2.0 for updated desktop tools',
      source_type: 'mlflow',
      source: 'mlflow-artifacts:/agent-plugins/local-tools/dev-upload-1-1-0',
      created_by: 'bob@example.com',
    },
    {
      version: '1.0.0',
      status: AgentPluginStatus.DEPRECATED,
      status_reason: 'Retired the original internal package',
      source_type: 'mlflow',
      source: 'mlflow-artifacts:/agent-plugins/local-tools/dev-upload',
      created_by: null,
    },
  ),
  createEntry(
    { name: 'experimental-review', description: 'Unpublished review tools', tags: { team: 'platform', owner: '' } },
    {
      version: '1.0.0-beta.10+build.12',
      status: AgentPluginStatus.DRAFT,
      status_reason: 'Testing the next review pipeline',
      source_type: 'git',
      source: 'https://github.com/acme/plugins.git',
      ref: 'review-v2',
      subpath: 'experimental-review',
      aliases: ['preview'],
      tags: { pipeline: 'v2' },
    },
    {
      version: '1.0.0-beta.2+build.7',
      status: AgentPluginStatus.DRAFT,
      status_reason: 'Awaiting security review',
      source_type: 'git',
      source: 'https://github.com/acme/plugins.git',
      ref: 'main',
      subpath: 'experimental-review',
    },
    {
      version: '1.0.0-beta.1',
      status: AgentPluginStatus.DRAFT,
      source_type: 'git',
      source: 'https://github.com/acme/plugins.git',
      ref: 'initial-preview',
      subpath: 'experimental-review',
      tags: { pipeline: 'v1' },
    },
  ),
  createEntry(
    { name: 'legacy-tools', organization: 'platform', description: null },
    {
      status: AgentPluginStatus.DEPRECATED,
      status_reason: 'Use incident-response instead',
      source_type: 'zip',
      source: 'https://example.com/plugins/legacy-tools.zip',
    },
  ),
  createEntry(
    { name: 'setup-slack', organization: 'acme', description: 'Code review tools from a Git repository' },
    {
      source_type: 'git',
      source: 'https://github.com/acme/plugins.git',
      ref: 'v1.0.0',
      subpath: 'plugins/repo-review',
      skills: Array.from({ length: 10 }, (_) => `skills:/setup-slack-mcp/1`),
      mcp_servers: Object.fromEntries(
        Array.from({ length: 10 }, (_, index) => [
          `review-server-${index + 1}`,
          { endpoint_id: `ae-${(index + 1).toString(16).padStart(32, '0')}` },
        ]),
      ),
    },
  ),
  createEntry(
    { name: 'release-toolkit', organization: 'platform', description: 'Release tools distributed as a ZIP archive' },
    {
      source_type: 'zip',
      source: 'https://example.com/plugins/release-toolkit-1.0.0.zip',
      subpath: 'release-toolkit',
    },
  ),
  createEntry(
    {
      name: 'incident-response',
      organization: 'platform',
      latest_version: '10.2.0',
      description:
        'Investigate production incidents, correlate application logs with deployment history, identify affected services, and prepare a detailed incident report with remediation steps and follow-up actions.',
      tags: { team: 'platform', approved: 'true', 'owner/team': 'reliability' },
    },
    {
      version: '11.0.0-rc.1',
      status: AgentPluginStatus.DRAFT,
      status_reason: 'Validating the new triage playbook',
      aliases: ['next'],
      skills: ['skills:/@platform/triage/2', 'skills:/@platform/incident-report/4'],
      tags: { playbook: 'v11' },
    },
    {
      version: '10.2.0',
      aliases: ['production'],
      tags: { playbook: 'v10' },
      skills: ['skills:/@platform/triage/1', 'skills:/@platform/incident-report/3'],
      plugin_json: {
        $schema: 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json',
        name: 'incident-response',
        version: '10.2.0',
        description: 'Production diagnostics',
        keywords: ['observability', 'on-call'],
        author: { name: 'Site Reliability' },
      },
    },
    {
      version: '2.9.0',
      status: AgentPluginStatus.DEPRECATED,
      status_reason: 'Replaced by the v10 playbook',
      skills: ['skills:/@platform/triage/1'],
      tags: { playbook: 'v2' },
    },
  ),
  {
    plugin: createMockAgentPlugin({
      name: 'not-published',
      description: null,
      latest_version: null,
      status: null,
      source_type: null,
      asset_counts: { skills: 0, mcp_servers: 0 },
      aliases: [],
    }),
    versions: [],
  },
  ...Array.from({ length: 26 }, (_, index) =>
    createEntry({
      name: `team-tools-${String(index + 1).padStart(2, '0')}`,
      organization: index % 2 === 0 ? 'acme' : 'platform',
      description: `Team automation tools ${index + 1}`,
      tags: { team: index % 2 === 0 ? 'engineering' : 'platform' },
      icons: [{ src: 'https://github.com/mlflow.png', mimeType: 'image/png' }],
    }),
  ),
  createEntry(
    {
      name: 'long-version-list',
      organization: 'acme',
      description: 'Long version list',
      tags: { team: 'whatever', type: 'long' },
      icons: [{ src: 'https://github.com/mlflow.png', mimeType: 'image/png' }],
    },
    ...Array.from({ length: 120 }, (_, index) => ({ version: `1.0.${120 - index}` })),
  ),
];
