<script lang="ts">
	/* Settings > Updates: which programs do the fetching, and which version of each. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { HeldRoom, MoreAbout } from '$lib/components/common';
	import ActionRow from './ActionRow.svelte';
	import FactRow from './FactRow.svelte';
	import Unread from './Unread.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY } from './DownloadTools.search';

	type Tool = components['schemas']['DownloadTool'];
	type Unread = { key: string; name: string; unread: true };
	type Row = Tool | Unread;
	type Release = components['schemas']['DownloadToolRelease'];

	/* What each one is for, in a line. Keyed by the server's key so a tool the server adds later
	 * still draws (with no sentence) rather than not at all. */
	const PURPOSE: Record<string, string> = COPY.purpose;

	let tools = $state<Tool[] | null>(null);
	let unreadable = $state(false);
	let checking = $state(false);
	let release = $state<Release | null>(null);
	let checkFailed = $state(false);
	let failure = $state<unknown>(null);

	async function readTools(): Promise<void> {
		try {
			tools = (await api.get<components['schemas']['DownloadTools']>('/download-tools')).tools;
			unreadable = false;
		} catch {
			unreadable = true;
		}
	}

	onMount(() => void readTools());
	/* A tool is fetched or updated by a job, and a job that ends rings the jobs bell: the
	   versions on this pane follow it rather than waiting for the pane to be opened again. */
	whenChanged(jobChanges, () => void readTools());

	/* The programs before they are read: each one's key, which is its name, and nothing else. */
	const UNREAD: Unread[] = Object.keys(PURPOSE).map((key) => ({ key, name: key, unread: true }));

	function label(tool: Row): string {
		return tool.key === 'js-runtime' ? COPY.engine : tool.name;
	}

	function help(tool: Row): string {
		if ('unread' in tool) return PURPOSE[tool.key];
		const origin = tool.shipped
			? COPY.shipped
			: tool.version === null
				? COPY.missing
				: COPY.devicesOwn;
		return [PURPOSE[tool.key], origin].filter(Boolean).join(' ');
	}

	function fact(tool: Tool): string {
		if (tool.key === 'js-runtime') {
			if (tool.name === 'none') return COPY.noneFound;
			if (tool.name === 'unknown') return COPY.notResponding;
			return tool.version ? `${tool.name} ${tool.version}` : tool.name;
		}
		return tool.version ?? COPY.notResponding;
	}

	async function check(): Promise<void> {
		checking = true;
		checkFailed = false;
		try {
			release = await api.post<Release>('/download-tools/latest', { body: { tool: 'yt-dlp' } });
		} catch (error) {
			release = null;
			[checkFailed, failure] = [true, error];
		} finally {
			checking = false;
		}
	}

	/* What pressing the button found, as one sentence. Null until it has been pressed. */
	const found = $derived.by((): string | null => {
		if (checkFailed) return faultOr(failure, COPY.cannotCheck);
		if (release === null) return null;
		if (release.latest === null)
			return release.problem ? COPY.proxy[release.problem] : COPY.unreachable;
		if (release.newer) return COPY.newer(release.latest);
		return COPY.newest(release.latest);
	});
</script>

{#snippet checkRow()}
	<ActionRow
		id="updates.download_tools.yt-dlp"
		label={COPY.checkLabel}
		help={COPY.checkHelp}
		action={COPY.check}
		actionLabel={COPY.checkLabel}
		icon="search"
		busy={checking}
		onclick={check}
	>
		{#if found}<span role="status">{found}</span>{/if}
	</ActionRow>
{/snippet}

<SettingGroup id="updates.download_tools" heading={COPY.name} help={COPY.help}>
	{#if unreadable}
		<FactRow label={COPY.name} fact={COPY.cannotAsk} />
	{:else}
		<!-- Each program's name and what it is for are known before the read: they stand for real,
		     in the rows they keep, and only the version is on its way. The check is whole, and
		     the same press before the answer and after it. -->
		<HeldRoom what="updates.tools" waiting={tools === null}>
			<div class="rows" aria-busy={tools === null ? 'true' : undefined}>
				{#each tools ?? UNREAD as tool (tool.key)}
					<FactRow label={label(tool)} help={help(tool)}>
						{#if 'unread' in tool}<Unread of="fact" />{:else}<span class="fact">
								{fact(tool)}
							</span>{/if}
					</FactRow>
					{#if tool.key === 'yt-dlp'}{@render checkRow()}{/if}
				{/each}
			</div>
		</HeldRoom>
		<MoreAbout text={COPY.checkMore} />
	{/if}
</SettingGroup>

<style>
	/* The rows are the group's own: this only says they are being read. */
	.rows {
		display: contents;
	}

	.fact {
		color: var(--sift-ink-2);
		font: var(--text-body);
	}
</style>
