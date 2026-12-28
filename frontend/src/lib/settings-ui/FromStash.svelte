<script lang="ts">
	/* Migrate from Stash: name Stash's database file, read what is in it, and bring it into this
	 * library as a task. */
	import type { components } from '$lib/api/schema';
	import { onMount, untrack } from 'svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		Button,
		FirstFew,
		Fold,
		Problem,
		ShowMore,
		Switch,
		TextInput,
		Hint
	} from '$lib/components/common';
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

	/* The words for the pictures choice, the two counts it adds to the read, and the line that
	 * links to what Stash attached to nothing. */
	const MORE = {
		pictures: 'Import pictures from Stash',
		picturesHelp: (list: string) =>
			`Use the pictures Stash kept on ${list} as covers, wherever there's no cover yet.`,
		blobs: "Stash's blobs folder",
		blobsHelp:
			'Choose the folder where Stash keeps some of its pictures as files, so Sift can import those pictures too.',
		blobsPickerTitle: "Choose Stash's blobs folder",
		blobsPickerHelp: 'Open the folder where Stash keeps its pictures, then press Use this folder.',
		groups: (count: number) =>
			count === 1
				? '1 group, which becomes a Collection of its files'
				: `${counted(count)} groups, which become Collections of their files`,
		resume: (count: number) =>
			count === 1
				? '1 file that remembers where you left off'
				: `${counted(count)} files that remember where you left off`,
		unattached: (list: string, one: boolean) =>
			`${list} had no files in Stash. ${one ? 'It' : 'They'} came with favorites, ratings and stash-box links, so you can review the list and delete what you don't want:`,
		review: { people: 'People', sites: 'Sites', tags: 'Tags' },
		/* One of each kind, for a count of one. */
		reviewOne: { people: 'person', sites: 'Site', tags: 'Tag' }
	} as const;

	/** The walls a review opens, each filtered to what Stash attached to nothing. */
	const UNATTACHED_WALL = {
		people: '/people?created=stash_unattached',
		sites: '/sites?created=stash_unattached',
		tags: '/tags?created=stash_unattached'
	} as const;

	/** The files the chooser offers for Stash's database: its own name and the dated copies
	 * Stash keeps beside it, any other database file, and the `config.yml` that names one. */
	const STASH_FILES = ['stash-go.sqlite*', '*.sqlite', '*.sqlite3', '*.db', 'config.yml'];

	/** The job type the server runs a Stash import as. `STASH_IMPORT` in the server's slice. */
	const STASH_JOB = 'stash_import';

	type StashRead = components['schemas']['StashRead'];
	type WaitingPage = components['schemas']['StashWaitingPage'];
	type WaitingRow = components['schemas']['StashWaitingRow'];

	/** How many waiting files one read from the server holds. */
	const WAITING_PAGE = 50;

	let path = $state('');
	let reading = $state(false);
	let read = $state<StashRead | null>(null);
	/* The folders the read matched by name, Stash's and this library's. */
	const matched = $derived(Object.entries(read?.mapping ?? {}));
	const matchedSteps = new FirstFew(() => matched.length);
	let problem = $state<string | null>(null);
	let asking = $state(false);
	/** Asking for a new library: the name field and its press are drawn. */
	let naming = $state(false);
	let newName = $state<string>(COPY.defaultName);
	let creating = $state(false);
	let opening = $state<string | null>(null);
	/** What waits for its file, as much of it as is read, from the first. */
	let waiting = $state<Pick<WaitingPage, 'rows' | 'total'> | null>(null);
	let waitingProblem = $state<string | null>(null);
	/* A first few of what waits, and the next few a press; a page is read when a step needs it. */
	const waitingSteps = new FirstFew(() => waiting?.total ?? 0, {
		held: () => waiting?.rows.length ?? 0,
		fetch: readWaiting
	});

	/** The first `wanted` of what waits, at least a page: a list somebody opened stays as far open. */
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
	/** Bring Stash's pictures of People, Sites and Tags, and the blobs folder where it needs one. */
	let pictures = $state(true);
	let blobs = $state('');

	/* The folder the server offers is the starting value, once, so a folder somebody typed is
	   never replaced by a later read of the same answer. */
	$effect(() => {
		const offered = read?.blobs ?? '';
		if (offered !== '' && blobs === '') blobs = offered;
	});

	/** How the pictures come, as the two presses send it. */
	function chosen(): components['schemas']['BringStash'] {
		const on = offersPictures && pictures;
		return { pictures: on, blobs: on && read?.blobs ? blobs.trim() || null : null };
	}

	/* The run's own words are the record's: when it ends the read is asked again, and the line
	   under it then says what came across. */
	const importing = new DownloadWatch(
		STASH_JOB,
		async () => {
			read = await api.get<StashRead | null>('/stash-migration').catch(() => read);
			return read?.ran ? '' : COPY.finished;
		},
		COPY.lost
	);

	const RAN = { ...runWords(), ran: COPY.ran };

	/* The database the kept read came from names the row when the pane opens again. */
	function namedBy(kept: StashRead | null): void {
		if (path === '' && kept?.source) path = kept.source;
	}

	onMount(() => {
		void (async () => {
			try {
				read = await api.get<StashRead | null>('/stash-migration');
				namedBy(read);
			} catch {
				/* Nothing read yet is the ordinary answer; the row still draws. */
			}
			await importing.resume();
		})();
	});

	/* What waits moves when a landing brings a record across or a run replaces the list
	   (`waiting.py`), which rings the settings bell: the read is asked again, and the list with it. */
	whenChanged(settingChanges, () => {
		void (async () => {
			try {
				read = await api.get<StashRead | null>('/stash-migration');
			} catch {
				/* The list already drawn stays; the next bell asks again. */
			}
		})();
	});

	function said(error: unknown, fallback: string): string {
		return error instanceof ApiError ? (error.detail ?? error.message) : fallback;
	}

	/* The browser's way to choose: the chooser over the folders Sift has and this device, in a
	   sheet. A folder found through the device, or the system's own dialog, is given to Sift by the
	   choosing, as Add a folder does. */
	const picker = new Picker();
	const grants = new Grants();
	let picking = $state(false);
	let pressedAtTop = $state(false);
	/** What the open sheet is choosing: Stash's database file, or the folder of its blobs. */
	let pickingFor = $state<'database' | 'blobs'>('database');

	/** The folder a path on the server is in, by either separator. */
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
			// Closing the dialog without choosing is not an error and changes nothing.
			if (chosen === null) return;
			path = chosen;
			await readIt(folderOf(chosen));
			return;
		}
		pickingFor = 'database';
		await openPicker(STASH_FILES);
	}

	/* The blobs folder the same way: the machine's own folder dialog in the desktop application,
	   the folder picker in a browser. */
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

	/* The database is a FILE, never a folder: several can sit in one folder. */
	async function useChoice(event: SubmitEvent) {
		event.preventDefault();
		// The folder pressed last is the one taken, once it has opened.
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

	/** Read the database named; `given` is the folder it was found in outside the folders Sift has,
	 * given to Sift first, as choosing it there says to. */
	async function readIt(given?: string) {
		const chosen = path.trim();
		if (chosen === '') return;
		reading = true;
		problem = null;
		/* A new read replaces the copy the last one left, so what it found is gone with it:
		   offering to bring it in while this runs would ask for a file that is being written. */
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

	/* The counts, each a sentence of its own words, in the order a person checks them. */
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

	/* "1,200 People, 150 Sites and 3 Tags", only the kinds that have any. */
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

	/* What Stash attached to nothing, still here: each kind that has any, and its wall. */
	const unattached = $derived(
		(['people', 'sites', 'tags'] as const).filter((kind) => (read?.unattached?.[kind] ?? 0) > 0)
	);
	const unattachedTotal = $derived(
		unattached.reduce((sum, kind) => sum + (read?.unattached?.[kind] ?? 0), 0)
	);

	/* The list is read again, as far as it is open, whenever the read says anything waits; a run
	   under way replaces what waits, so nothing is drawn while one runs and it opens shut after. */
	$effect(() => {
		const total = read?.waiting ?? 0;
		if (total === 0 || importing.running) {
			waiting = null;
			untrack(() => waitingSteps.fewer());
			return;
		}
		void readWaiting(untrack(() => waiting?.rows.length ?? 0));
	});

	/* What waits on one file, each part a sentence of its own: its stars as this account draws
	   them, its markers by title and where they start, then its People, Sites and Tags by name. */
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

<!-- The row: the database chosen, the press that chooses it, and the press that reads it again. -->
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
				<!-- A library that already came across says so, or the press reads as never pressed. -->
				<p class="warning" role="status">
					<LastRun run={read.ran} words={RAN} />
				</p>
				{#if unattached.length > 0}
					<!-- What Stash attached to nothing, each kind one press from its own wall filtered
					     to exactly those rows. -->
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
				<!-- The pictures ride with either press: a choice about what comes, asked before it. -->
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

	/* The name and its two presses on one line, wrapping where a phone has no room for all three. */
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

	/* The presses that answer what was read, at the edge every control ends on. */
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

	/* The file or folder chosen, as long as it is, free to break anywhere. */
	.chosen {
		overflow-wrap: anywhere;
		color: var(--sift-ink-2);
	}

	/* The folder sheet: the list, what to do with it, then its two presses at the far edge. */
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

	/* The one sentence here about what changes in this library, in the reader's own ink. */
	.warning {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink);
	}
	/* What waits: one entry per file, its name and kind on the first line, then each path Stash
	   had it at, then what waits on it, in the row's small type. */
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

	/* The pane's rows and the read-back under them, one column at the pane's own gap. */
	.from-stash {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
</style>
