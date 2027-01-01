<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import NameTemplateField from './NameTemplateField.svelte';
	import { Button, Fold, Problem, Select } from '$lib/components/common';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import FolderSheet from '$lib/library/FolderSheet.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY } from './NamingTemplate.search';
	import { FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
	import { folderFor, LIBRARY_STEPS } from './download-folder';
	import { movable } from '$lib/library/movable.svelte';
	import { saveDownloadFolder } from '$lib/library/destinations.svelte';
	import { disambiguate } from '$lib/library/folder-names';
	import type { components } from '$lib/api/schema';
	import { momentary } from '$lib/tips/greyed';

	type SiteOption = components['schemas']['SiteOptionItem'];
	type SiteOptions = components['schemas']['SiteOptionsResponse'];

	type SupportedSite = components['schemas']['SupportedSite'];
	type Downloader = components['schemas']['DownloaderChoice'];

	const EVERYTHING = '*default*';
	const UNSET = '';

	let template = $state<string | null>(null);
	let destination = $state(UNSET);
	let tokens = $state<Record<string, string>>({});
	let downloaders = $state<Downloader[]>([]);
	let tool = $state('');
	let sites = $state<SiteOption[]>([]);
	let known = $state<SupportedSite[]>([]);
	let problem = $state<string | null>(null);
	let adding = $state<string | undefined>(undefined);

	let storedTemplate: string | null = null;

	const unsaved = new Set<string>();

	async function readOptions(): Promise<void> {
		try {
			const [options, supported] = await Promise.all([
				api.get<SiteOptions>('/site-options'),
				api.get<SupportedSite[]>('/supported-sites')
			]);
			if (template === storedTemplate) template = options.default.naming ?? null;
			storedTemplate = options.default.naming ?? null;
			destination = options.default.dest_folder_id ?? UNSET;
			tool = options.default.downloader ?? '';
			tokens = options.tokens;
			downloaders = options.downloaders;
			for (const one of options.sites) unsaved.delete(one.scope);
			sites = [...options.sites, ...sites.filter((one) => unsaved.has(one.scope))];
			known = supported;
			problem = null;
		} catch (error) {
			problem = faultOr(error, COPY.cannotLoad);
		}
	}

	onMount(() => {
		void (async () => {
			await readOptions();
			await movable.ensure();
		})();
	});
	whenChanged(settingChanges, () => void readOptions());

	const placed = $derived(
		disambiguate(
			movable.folders.map((folder) => ({
				value: folder.id,
				label: folder.name,
				path: folder.path || folder.name
			}))
		)
	);

	function destinations(first: { label: string; detail?: string }) {
		return [{ value: UNSET, ...first }, ...placed];
	}

	const followsDefault = $derived.by(() => {
		if (destination === UNSET) return { label: COPY.notSet };
		const named = placed.find((one) => one.value === destination);
		if (!named) return { label: COPY.followFolder };
		return { label: COPY.followFolder, detail: named.label };
	});

	const toolOptions = $derived(downloaders.map((one) => ({ value: one.value, label: one.label })));

	function nameOf(scope: string): string {
		return known.find((site) => site.key === scope)?.name ?? scope;
	}

	function shippedOf(scope: string): string {
		return known.find((site) => site.key === scope)?.default_naming ?? '';
	}

	function wordsOf(scope: string): string[] {
		return known.find((site) => site.key === scope)?.name_words ?? Object.keys(tokens);
	}

	const addable = $derived(
		known
			.filter((site) => site.supported && !sites.some((one) => one.scope === site.key))
			.map((site) => ({ value: site.key, label: site.name }))
	);

	async function store(
		scope: string,
		naming: string | null,
		folderId: string,
		downloader: string
	): Promise<boolean> {
		try {
			await api.put(`/site-options/${encodeURIComponent(scope)}`, {
				body: {
					naming,
					dest_folder_id: folderId || null,
					downloader: downloader || null
				}
			});
			return true;
		} catch (error) {
			const said = error instanceof ApiError ? error.detail : null;
			toasts.show(said ?? COPY.notSaved, { tone: 'error', failure: error });
			return false;
		}
	}

	const saveDefault = () => void store(EVERYTHING, template, destination, tool);

	async function chooseDefault(id: string, added = false): Promise<void> {
		const previous = destination;
		destination = id;
		const named = placed.find((one) => one.value === id)?.label;
		if (!(await saveDownloadFolder(id || null, named, added))) destination = previous;
	}

	let choosing = $state(false);
	let sheet = $state<FolderSheet>();
	let sheetOpen = $state(false);

	async function useFolderAt(path: string): Promise<void> {
		const wanted = path.trim();
		if (!wanted || choosing) return;
		choosing = true;
		try {
			let added = false;
			const id = await folderFor(wanted, {
				...LIBRARY_STEPS,
				addRoot: async (at) => {
					await LIBRARY_STEPS.addRoot(at);
					added = true;
				}
			});
			movable.forget();
			await movable.ensure();
			await chooseDefault(id, added);
		} catch (error) {
			const said =
				error instanceof ApiError ? error.detail : error instanceof Error ? error.message : null;
			toasts.show(said || COPY.notSaved, { tone: 'error', failure: error });
		} finally {
			choosing = false;
		}
	}

	function onSite(scope: string, changes: Partial<SiteOption>): void {
		const before = sites.find((one) => one.scope === scope);
		const after = {
			...(before ?? { scope, naming: null, dest_folder_id: null, downloader: null }),
			...changes
		};
		sites = sites.map((one) => (one.scope === scope ? after : one));
		void (async () => {
			const stored = await store(
				scope,
				after.naming ?? null,
				after.dest_folder_id ?? UNSET,
				after.downloader ?? ''
			);
			if (stored) unsaved.delete(scope);
			else if (before) sites = sites.map((one) => (one.scope === scope ? before : one));
		})();
	}

	function add(scope: string): void {
		if (!scope || sites.some((one) => one.scope === scope)) return;
		adding = undefined;
		unsaved.add(scope);
		sites = [...sites, { scope, naming: null, dest_folder_id: null, downloader: null }];
	}

	async function follow(scope: string): Promise<void> {
		try {
			await api.del(`/site-options/${encodeURIComponent(scope)}`);
			unsaved.delete(scope);
			sites = sites.filter((one) => one.scope !== scope);
		} catch (error) {
			toasts.show(COPY.notUndone, { tone: 'error', failure: error });
		}
	}
</script>

<SettingGroup id="downloads.name_template" heading={COPY.heading} />

<section class="group">
	<Problem message={problem} />

	<LabelledRow
		id="downloads.default_folder"
		label={COPY.folder}
		help={COPY.folderHelp}
		disclosure={COPY.folderMore}
		wide
		besideField
	>
		<div class="folder" class:unset={destination === UNSET}>
			{#if movable.foldersRead === 'failed' && !problem}
				<Problem message={FOLDERS_UNREAD} />
			{:else}
				<Select
					label={COPY.defaultFolder}
					value={destination}
					options={destinations({ label: COPY.notSet })}
					disabled={momentary(choosing)}
					onValueChange={(chosen: string) => void chooseDefault(chosen)}
				/>
			{/if}
			<Button disabled={momentary(choosing)} icon="folder" onclick={() => void sheet?.show()}>
				{COPY.choose}
			</Button>
		</div>
	</LabelledRow>

	<FolderSheet
		bind:this={sheet}
		bind:open={sheetOpen}
		title={COPY.picker.title}
		help={COPY.picker.help}
		use={COPY.picker.use}
		onchoose={({ path }) => void useFolderAt(path)}
	/>

	<NameTemplateField
		value={template}
		words={Object.keys(tokens)}
		{tokens}
		label={COPY.otherAddresses}
		help={COPY.otherAddressesHelp}
		onsave={(next: string | null) => {
			template = next;
			saveDefault();
		}}
	/>

	{#if known.length > 0}
		<SettingGroup heading={COPY.perSite.name} help={COPY.perSite.help} />

		{#if sites.length === 0}
			<p class="lede">{COPY.noneYet}</p>
		{:else}
			<ul class="sites">
				{#each sites as site (site.scope)}
					<li>
						<Fold summary={nameOf(site.scope)}>
							<div class="who">
								<p class="after">{COPY.afterReset(nameOf(site.scope))}</p>
								<Button
									onclick={() => void follow(site.scope)}
									aria-label={COPY.resetSite(nameOf(site.scope))}
								>
									{COPY.reset}
								</Button>
							</div>

							<LabelledRow label={COPY.siteFolder}>
								<Select
									value={site.dest_folder_id ?? UNSET}
									options={destinations(followsDefault)}
									label={COPY.folderFor(nameOf(site.scope))}
									onValueChange={(chosen: string) =>
										onSite(site.scope, { dest_folder_id: chosen || null })}
								/>
							</LabelledRow>

							<LabelledRow label={COPY.downloader}>
								<Select
									value={site.downloader ?? ''}
									options={toolOptions}
									label={COPY.downloaderFor(nameOf(site.scope))}
									onValueChange={(chosen: string) =>
										onSite(site.scope, { downloader: chosen || null })}
								/>
							</LabelledRow>

							<NameTemplateField
								value={site.naming ?? null}
								shipped={shippedOf(site.scope)}
								site={nameOf(site.scope)}
								words={wordsOf(site.scope)}
								{tokens}
								scope={site.scope}
								label={COPY.name}
								onsave={(next: string | null) => onSite(site.scope, { naming: next })}
							/>
						</Fold>
					</li>
				{/each}
			</ul>
		{/if}

		{#if addable.length > 0}
			<LabelledRow label={COPY.addSite}>
				{#key sites.length}
					<Select
						value={adding}
						options={addable}
						label={COPY.selectSite}
						placeholder={COPY.selectSite}
						onValueChange={add}
					/>
				{/key}
			</LabelledRow>
		{/if}
	{/if}
</section>

<style>
	.group {
		margin-block-end: var(--space-6);
	}

	.lede {
		margin-block-end: var(--space-3);
	}

	.sites {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.sites li {
		padding-block: var(--space-3);
	}

	.sites li + li {
		border-block-start: 1px solid var(--sift-line);
	}

	.who {
		display: flex;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-4);
		margin-block: var(--space-2);
	}

	.after {
		flex: 1;
		margin: 0;
		margin-inline-end: auto;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.folder {
		display: flex;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.folder > :global(.ui-select) {
		flex: 0 1 auto;
		min-inline-size: 0;
	}

	.folder.unset {
		flex-wrap: wrap;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.folder {
			flex-wrap: wrap;
		}
	}
</style>
