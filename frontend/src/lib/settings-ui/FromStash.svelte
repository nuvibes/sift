<script lang="ts">
	import type { components } from '$lib/api/schema';
	import { onMount, untrack } from 'svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import FolderPicker from '$lib/library/FolderPicker.svelte';
	import { Picker } from '$lib/library/picker.svelte';
	import { Grants } from '$lib/library/grants-state.svelte';
	import { bridge } from '$lib/bridge';
	import PathText from '$lib/components/PathText.svelte';
	import { clock } from '$lib/edit/edit.svelte';
	import { ratingScale } from '$lib/library/rating.svelte';
	import { ApiError, api } from '$lib/api/client';
	import { readTo } from '$lib/api/read-to';
	import { counted } from '$lib/entity/entity-counts';
	import { DownloadWatch, sayWaiting } from '$lib/jobs/watch-download.svelte';
	import LastRun from '$lib/jobs/LastRun.svelte';
	import { runWords } from '$lib/jobs/last-run';
	import { COPY as PANE } from './Backup.search';
	import { followSwitch } from './follow-switch';
	import { serverBootId } from '$lib/shell/health';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const COPY = PANE.switcher.stash;

	const MORE = {
		pictures: 'Import pictures from Stash',
		picturesHelp: (list: string) =>
			`Use Stash's pictures as covers for ${list} that don't have one yet.`,
		blobs: "Stash's blobs folder",
		blobsHelp: 'Choose the folder where Stash saves pictures, so Sift can import them too.',
		blobsPickerTitle: "Choose Stash's blobs folder",
		blobsPickerHelp: 'Open the folder where Stash keeps its pictures, then click Use this folder.',
		groups: (count: number) =>
			count === 1
				? '1 group, which becomes a Collection of its files'
				: `${counted(count)} groups, which become Collections of their files`,
		resume: (count: number) =>
			count === 1
				? '1 file that remembers where you left off'
				: `${counted(count)} files that remember where you left off`,
		unattached: (list: string, one: boolean) =>
			`${list} ${one ? "doesn't" : "don't"} have any files in Stash. ${one ? 'It has' : 'They have'} Favorites, ratings or stash-box links, so review the list and delete what you don't want:`,
		review: { people: 'People', sites: 'Sites', tags: 'Tags' },
		reviewOne: { people: 'person', sites: 'Site', tags: 'Tag' }
	} as const;

	const UNATTACHED_WALL = {
		people: '/people?created=stash_unattached',
		sites: '/sites?created=stash_unattached',
		tags: '/tags?created=stash_unattached'
	} as const;

	const STASH_FILES = ['stash-go.sqlite*', '*.sqlite', '*.sqlite3', '*.db', 'config.yml'];

	const STASH_JOB = 'stash_import';

	type StashRead = components['schemas']['StashRead'];
	type WaitingPage = components['schemas']['StashWaitingPage'];
	type WaitingRow = components['schemas']['StashWaitingRow'];

	const WAITING_PAGE = 50;

	let path = $state('');
	let reading = $state(false);
	let read = $state<StashRead | null>(null);
	const matched = $derived(Object.entries(read?.mapping ?? {}));
	const matchedSteps = new FirstFew(() => matched.length);
	let problem = $state<string | null>(null);
	let asking = $state(false);
	let naming = $state(false);
	let newName = $state<string>(COPY.defaultName);
	let creating = $state(false);
	let opening = $state<string | null>(null);
	let waiting = $state<Pick<WaitingPage, 'rows' | 'total'> | null>(null);
	let waitingProblem = $state<string | null>(null);
	const waitingSteps = new FirstFew(() => waiting?.total ?? 0, {
		held: () => waiting?.rows.length ?? 0,
		fetch: readWaiting
	});

	async function readWaiting(wanted: number): Promise<void> {
		try {
			const { items, total } = await readTo(
				async (offset, limit) => {
					const page = await api.get<WaitingPage>('/stash-migration/waiting', {
						query: { offset, limit }
					});
					return { items: page.rows, total: page.total };
				},
				(row) => row.id,
				Math.max(WAITING_PAGE, wanted)
			);
			waiting = { rows: items, total };
			waitingProblem = null;
		} catch (error) {
			waitingProblem = said(error, COPY.cannotListWaiting);
		}
	}
	let pictures = $state(true);
	let blobs = $state('');

	$effect(() => {
		const offered = read?.blobs ?? '';
		if (offered !== '' && blobs === '') blobs = offered;
	});

	function chosen(): components['schemas']['BringStash'] {
		const on = offersPictures && pictures;
		return { pictures: on, blobs: on && read?.blobs ? blobs.trim() || null : null };
	}

	const importing = new DownloadWatch(
		STASH_JOB,
		async () => {
			read = await api.get<StashRead | null>('/stash-migration').catch(() => read);
			return read?.ran ? '' : COPY.finished;
		},
		COPY.lost
	);

	const RAN = { ...runWords(), ran: COPY.ran };

	function namedBy(kept: StashRead | null): void {
		if (path === '' && kept?.source) path = kept.source;
	}

	onMount(() => {
		void (async () => {
			try {
				read = await api.get<StashRead | null>('/stash-migration');
				namedBy(read);
			} catch {}
			await importing.resume();
		})();
	});

	whenChanged(settingChanges, () => {
		void (async () => {
			try {
				read = await api.get<StashRead | null>('/stash-migration');
			} catch {}
		})();
	});

	function said(error: unknown, fallback: string): string {
		return error instanceof ApiError ? (error.detail ?? error.message) : fallback;
	}

	const picker = new Picker();
	const grants = new Grants();
	let picking = $state(false);
	let pressedAtTop = $state(false);
	let pickingFor = $state<'database' | 'blobs'>('database');

	function folderOf(chosen: string): string {
		return chosen.slice(0, Math.max(chosen.lastIndexOf('/'), chosen.lastIndexOf('\\')));
	}

	async function openPicker(names: string[]) {
		picker.names = names;
		picker.scope = 'granted';
		pressedAtTop = false;
		await picker.openForSheet();
		picking = true;
	}

	async function choose() {
		if (bridge.canChooseFile()) {
			const chosen = await bridge.chooseFile();
			if (chosen === null) return;
			path = chosen;
			await readIt(folderOf(chosen));
			return;
		}
		pickingFor = 'database';
		await openPicker(STASH_FILES);
	}

	async function chooseBlobs() {
		if (bridge.canChooseFolder()) {
			const chosen = await bridge.chooseFolder();
			if (chosen === null) return;
			await grants.ensure(chosen);
			blobs = chosen;
			return;
		}
		pickingFor = 'blobs';
		await openPicker([]);
	}

	async function useChoice(event: SubmitEvent) {
		event.preventDefault();
		if (picker.loading) return;
		const database = pickingFor === 'database';
		const chosen = database ? picker.file : picker.selected;
		if (!chosen) {
			pressedAtTop = true;
			return;
		}
		picking = false;
		const found = picker.scope === 'machine' ? picker.path : undefined;
		if (!database) {
			if (found !== undefined) await grants.ensure(chosen.path);
			blobs = chosen.path;
			return;
		}
		path = chosen.path;
		await readIt(found);
	}

	async function readIt(given?: string) {
		const chosen = path.trim();
		if (chosen === '') return;
		reading = true;
		problem = null;
		read = null;
		asking = false;
		naming = false;
		if (given !== undefined) await grants.ensure(given);
		try {
			read = await api.post<StashRead>('/stash-migration/read', { body: { path: chosen } });
			asking = false;
		} catch (error) {
			problem = said(error, COPY.cannotRead);
		} finally {
			reading = false;
		}
	}

	async function bringIn() {
		problem = null;
		try {
			const started = await api.post<components['schemas']['StashRunStarted']>(
				'/stash-migration/run',
				{ body: chosen() }
			);
			importing.follow(started.job_id);
			asking = false;
		} catch (error) {
			problem = said(error, COPY.cannotRun);
		}
	}

	async function bringIntoNew() {
		const name = newName.trim();
		if (name === '') return;
		problem = null;
		creating = true;
		const before = await serverBootId();
		try {
			await api.post<components['schemas']['StashSwitch']>('/stash-migration/new-library', {
				body: { name, ...chosen() }
			});
		} catch (error) {
			problem = said(error, COPY.cannotCreate);
			creating = false;
			return;
		}
		naming = false;
		opening = name;
		if (!(await followSwitch(before))) {
			opening = null;
			creating = false;
			problem = COPY.stillOpening;
		}
	}

	const n = (key: string): number => Number(read?.summary?.[key] ?? 0);

	const lines = $derived(
		read === null
			? []
			: [
					COPY.people(n('people')),
					COPY.sites(n('sites'), n('sites_with_a_parent')),
					COPY.tags(n('tags'), n('tags_with_one_parent'), n('tags_with_several_parents')),
					COPY.scenes(n('scenes'), n('rated_scenes')),
					COPY.images(n('images'), n('images_in_zips')),
					COPY.galleries(n('galleries')),
					COPY.markers(n('markers_with_an_end') + n('markers_without_an_end')),
					COPY.favorites(n('favorite_people'), n('favorite_sites'), n('favorite_tags')),
					COPY.matchedIds(
						n('people_with_a_box_id'),
						n('sites_with_a_box_id'),
						n('scenes_with_a_box_id')
					),
					COPY.filters(n('saved_filters'), n('filters_over_files')),
					...(n('groups') > 0 ? [MORE.groups(n('groups'))] : []),
					...(n('scenes_with_a_resume_point') > 0
						? [MORE.resume(n('scenes_with_a_resume_point'))]
						: [])
				]
	);

	function kinds(people: number, sites: number, tags: number): string {
		const said = [
			[people, MORE.reviewOne.people, MORE.review.people],
			[sites, MORE.reviewOne.sites, MORE.review.sites],
			[tags, MORE.reviewOne.tags, MORE.review.tags]
		]
			.filter(([count]) => Number(count) > 0)
			.map(([count, one, many]) => `${counted(Number(count))} ${Number(count) === 1 ? one : many}`);
		return said.length <= 1
			? (said[0] ?? '')
			: `${said.slice(0, -1).join(', ')} and ${said.at(-1)}`;
	}

	const offersPictures = $derived(
		n('people_with_a_picture') + n('sites_with_a_picture') + n('tags_with_a_picture') > 0
	);

	const unattached = $derived(
		(['people', 'sites', 'tags'] as const).filter((kind) => (read?.unattached?.[kind] ?? 0) > 0)
	);
	const unattachedTotal = $derived(
		unattached.reduce((sum, kind) => sum + (read?.unattached?.[kind] ?? 0), 0)
	);

	$effect(() => {
		const total = read?.waiting ?? 0;
		if (total === 0 || importing.running) {
			waiting = null;
			untrack(() => waitingSteps.fewer());
			return;
		}
		void readWaiting(untrack(() => waiting?.rows.length ?? 0));
	});

	function waitsOn(row: WaitingRow): string[] {
		const parts: string[] = [];
		const stars = ratingScale.shown(row.rating ?? null);
		if (stars !== null) parts.push(COPY.stars(stars));
		if (row.markers.length > 0) {
			const at = row.markers.map((one) => COPY.markerAt(one.title, clock(one.start_ms)));
			parts.push(COPY.markersAre(at.join(', ')));
		}
		if (row.people.length > 0) parts.push(COPY.peopleAre(row.people.join(', ')));
		if (row.sites.length > 0) parts.push(COPY.sitesAre(row.sites.join(', ')));
		if (row.tags.length > 0) parts.push(COPY.tagsAre(row.tags.join(', ')));
		return parts;
	}

	const status = $derived(
		importing.waiting
			? sayWaiting(importing.position)
			: COPY.running(Math.round(importing.fraction * 100))
	);
</script>

<div class="from-stash">
	<LabelledRow id="backup.stash" label={COPY.name} help={COPY.help} disclosure={COPY.helpMore} wide>
		{#snippet foot()}
			<span class="chosen" id="stash-path">
				{#if path}<PathText {path} />{:else}{COPY.nothingChosen}{/if}
			</span>
		{/snippet}
		<Hint onlyWhy heading={COPY.choose} sentence={importing.running ? GREYED.importRunning : ''}>
			<Button
				tone="secondary"
				icon="folder"
				onclick={() => void choose()}
				disabled={reading || importing.running}
			>
				{COPY.choose}
			</Button>
		</Hint>
		<Hint
			onlyWhy
			heading={COPY.read}
			sentence={importing.running ? GREYED.importRunning : path.trim() ? '' : GREYED.noFile}
		>
			<Button
				icon="find_in_page"
				onclick={() => void readIt()}
				disabled={reading || path.trim() === '' || importing.running}
				aria-busy={reading}
			>
				{COPY.read}
			</Button>
		</Hint>
	</LabelledRow>

	<Problem message={problem} />

	<Modal
		bind:open={picking}
		title={pickingFor === 'blobs' ? MORE.blobsPickerTitle : COPY.pickerTitle}
	>
		<form class="stash-folder" onsubmit={(event) => void useChoice(event)}>
			<FolderPicker {picker} device labelledBy="stash-folders" describedBy="stash-folders-help" />
			<p class="note" id="stash-folders-help">
				{pickingFor === 'blobs' ? MORE.blobsPickerHelp : COPY.pickerHelp}
			</p>
			{#if pressedAtTop && (pickingFor === 'blobs' ? picker.selected === null : picker.file === null)}
				<p class="note" role="alert">
					{pickingFor === 'blobs' ? COPY.pickerAtTop : COPY.pickerNoFile}
				</p>
			{/if}
			<div class="picker-actions">
				<Button onclick={() => (picking = false)}>{COPY.cancel}</Button>
				<Button type="submit" tone="primary" icon="check" disabled={momentary(picker.loading)}>
					{pickingFor === 'blobs' ? COPY.useFolder : COPY.useFile}
				</Button>
			</div>
		</form>
	</Modal>

	{#if read !== null && !importing.running}
		<div class="read" role="group" aria-label={COPY.readHeading}>
			<p class="note">{COPY.readSays(String(read.summary?.version ?? ''))}</p>
			<ul class="counts">
				{#each lines as line (line)}<li>{line}</li>{/each}
			</ul>
			<p class="note">
				{matched.length > 0 ? COPY.matched(matched) : COPY.noneMatched}
			</p>
			{#if matched.length > 1}
				<Fold summary={COPY.matchedFold} id="stash-matched">
					<ul class="counts">
						{#each matchedSteps.of(matched) as [theirs, here] (theirs)}
							<li>{COPY.matchedPair(theirs, here)}</li>
						{/each}
					</ul>
					<ShowMore of={matchedSteps} noun={COPY.matchedNoun} />
				</Fold>
			{/if}
			<Fold summary={COPY.notComingFold} id="stash-not-coming">
				<ul class="counts">
					{#each COPY.notComing as line (line)}<li>{line}</li>{/each}
				</ul>
			</Fold>
			{#if read.ran}
				<p class="warning" role="status">
					<LastRun run={read.ran} words={RAN} />
				</p>
				{#if unattached.length > 0}
					<p class="note">
						{MORE.unattached(
							kinds(
								read.unattached?.people ?? 0,
								read.unattached?.sites ?? 0,
								read.unattached?.tags ?? 0
							),
							unattachedTotal === 1
						)}
						{#each unattached as kind, index (kind)}<a
								href={UNATTACHED_WALL[kind]}
								data-unattached={kind}
							>
								{MORE.review[kind]}
							</a>{index < unattached.length - 1 ? ', ' : '.'}{/each}
					</p>
				{/if}
			{/if}
			{#if (read.waiting ?? 0) > 0}
				<div id="stash-waiting">
					<p class="note">{COPY.waitingLede}</p>
					<Problem message={waitingProblem} />
					{#if waiting !== null}
						<ul class="waiting-rows">
							{#each waitingSteps.of(waiting.rows) as row (row.id)}
								{@const carries = waitsOn(row)}
								<li>
									<span class="what">
										<span class="label">{row.label}</span><span class="kind">
											{COPY.kindOf(row.kind)}
										</span>
									</span>
									{#each row.paths as path (path)}<span class="path">
											<PathText {path} />
										</span>{/each}
									{#if carries.length > 0}<span class="carries">{carries.join('. ')}</span>{/if}
								</li>
							{/each}
						</ul>
						<ShowMore of={waitingSteps} noun={COPY.waitingNoun} />
					{/if}
				</div>
			{/if}
			{#if offersPictures}
				<LabelledRow
					label={MORE.pictures}
					help={MORE.picturesHelp(
						kinds(n('people_with_a_picture'), n('sites_with_a_picture'), n('tags_with_a_picture'))
					)}
				>
					<Switch label={MORE.pictures} bind:checked={pictures} disabled={momentary(creating)} />
				</LabelledRow>
				{#if pictures && read.blobs}
					<LabelledRow label={MORE.blobs} help={MORE.blobsHelp} wide>
						{#snippet foot()}
							<span class="chosen" id="stash-blobs">
								{#if blobs}<PathText path={blobs} />{:else}{COPY.nothingChosen}{/if}
							</span>
						{/snippet}
						<Button
							tone="secondary"
							icon="folder"
							onclick={() => void chooseBlobs()}
							disabled={momentary(creating)}
						>
							{COPY.choose}
						</Button>
					</LabelledRow>
				{/if}
			{/if}
			{#if naming}
				<p class="warning">{COPY.newSays}</p>
				<LabelledRow wide besideField>
					<!-- DRESSED BY: .name (LabelledRow styles the label snippet its caller writes) -->
					{#snippet name()}<label class="name" for="stash-new-name">{COPY.newName}</label>{/snippet}
					<div class="naming">
						<TextInput
							id="stash-new-name"
							bind:value={newName}
							maxlength={64}
							disabled={momentary(creating)}
						/>
						<Hint onlyWhy heading={COPY.create} sentence={newName.trim() ? '' : GREYED.noName}>
							<Button
								icon="add"
								onclick={() => void bringIntoNew()}
								disabled={creating || newName.trim() === ''}
								aria-busy={creating}
							>
								{COPY.create}
							</Button>
						</Hint>
						<Button tone="ghost" disabled={momentary(creating)} onclick={() => (naming = false)}>
							{COPY.cancel}
						</Button>
					</div>
				</LabelledRow>
			{:else if asking}
				<p class="warning">{COPY.changes}</p>
				<div class="line">
					<Button icon="upload" onclick={() => void bringIn()}>{COPY.confirm}</Button>
					<Button tone="ghost" onclick={() => (asking = false)}>{COPY.cancel}</Button>
				</div>
			{:else}
				<div class="line">
					<Button icon="upload" onclick={() => (naming = true)}>{COPY.intoNew}</Button>
					<Button icon="upload" onclick={() => (asking = true)}>
						{read.ran ? COPY.bringInAgain : COPY.bringIn}
					</Button>
				</div>
			{/if}
		</div>
	{/if}
	{#if opening !== null}
		<p class="note" role="status">{COPY.opening(opening)}</p>
	{:else if importing.running}
		<p class="note" role="status">{status}</p>
	{:else if importing.outcome}
		<p class="note" role="status">{importing.outcome}</p>
	{/if}
</div>

<style>
	.read {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-3);
	}

	.naming {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		inline-size: 100%;
	}

	.naming > :global(.text-input) {
		flex: 1 1 8rem;
	}

	.line {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		padding-block: var(--space-2) var(--space-4);
	}

	.counts {
		margin: 0;
		padding-inline-start: var(--space-5);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.chosen {
		overflow-wrap: anywhere;
		color: var(--sift-ink-2);
	}

	.stash-folder {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-4);
	}

	.picker-actions {
		display: flex;
		gap: var(--space-2);
		margin-block-start: var(--space-2);
	}

	.picker-actions > :global(:first-child) {
		margin-inline-start: auto;
	}

	.warning {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink);
	}
	.waiting-rows {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.waiting-rows li {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.what {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-2);
	}

	.label {
		color: var(--sift-ink);
		font-weight: 600;
	}

	.kind,
	.carries {
		color: var(--sift-ink-3);
	}

	.path {
		overflow-wrap: anywhere;
	}

	.from-stash {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
</style>
