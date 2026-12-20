<script lang="ts">
	/* LIVE: nothing moves it (the library's name is read at each export and never kept) */
	import { onMount } from 'svelte';
	import {
		ChooseFile,
		Empty,
		Fold,
		LabelledRow,
		MoreAbout,
		NarrowBox,
		Pager,
		Problem,
		Scroller,
		SettingLink
	} from '$lib/components/common';
	import type { SettingEntry } from '$lib/settings-ui/settings';
	import SettingRow from './SettingRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import ActionRow from './ActionRow.svelte';
	import FolderImportRow from './FolderImportRow.svelte';
	import { COPY } from './Faces.search';
	import {
		FACES_ENABLED_KEY as ENABLED_KEY,
		type KnownPerson,
		startersOffer,
		useStarters
	} from '$lib/people/faces.svelte';
	import { exportPack, importPack, type PackImported } from '$lib/people/fingerprint-packs';
	import type { WaitingFingerprints } from '$lib/people/fingerprint-offers';
	import { folderImport } from '$lib/people/folder-import.svelte';
	import { KnownList } from './known-list.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { ApiError } from '$lib/api/client';
	import { counted } from '$lib/entity/entity-counts';
	import DataRows, { type Column } from '$lib/components/common/DataRows.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import WaitingForAFace from './WaitingForAFace.svelte';
	import InstalledPacks from './InstalledPacks.svelte';
	import ExportPeopleSheet from './ExportPeopleSheet.svelte';
	import { stampForAFileName } from '$lib/shell/when';

	let {
		enabled,
		entries,
		consentEntry,
		save
	}: {
		enabled: boolean;
		entries: Map<string, SettingEntry>;
		consentEntry: SettingEntry | undefined;
		save: (key: string, value: unknown) => Promise<void>;
	} = $props();

	/* The people list's columns: each count right-aligned under a heading naming what it counts. */
	const KNOWN_COLUMNS: readonly Column[] = [
		{ id: 'who', width: 'minmax(0, 1fr)' },
		{ id: 'faces', label: 'Confirmed faces', width: '9rem', align: 'end' },
		{ id: 'starters', label: 'Starters', width: '6rem', align: 'end' }
	];
	/* Where a person has none of a count: quieter than a figure, so a zero is not read as data. */
	const NONE = '\u2014';

	/* A file taken in says what came, never who: the pass after it decides that by face. */
	let packFile = $state<File | null>(null);
	/* Whether an entry whose faces match nobody's becomes a new person: a stored setting. */
	const PEOPLE_FROM_FILES_KEY = 'faces.people_from_files';
	const peopleFromFiles = $derived(entries.get(PEOPLE_FROM_FILES_KEY));

	let importing = $state(false);
	let imported = $state<PackImported | null>(null);

	/* Said after an import that held new faces: the pass over them is queued immediately. */
	const RECOGNIZING_STARTED = ' Sift has started recognizing who they are in your library.';

	/* How many faces a file brought and how many people it holds, then that recognizing has
	   started when recognition is on (off, the line under it says what waits). */
	function packSaid(done: PackImported): string {
		if (done.added === 0) return 'Nothing new in this file. Its faces were already here.';
		const faces = `${counted(done.added)} ${done.added === 1 ? 'face' : 'faces'}`;
		const who = `${counted(done.people)} ${done.people === 1 ? 'person' : 'people'}`;
		return `Took in ${faces} of ${who}.${done.recognizing ? RECOGNIZING_STARTED : ''}`;
	}
	let packError = $state<string | null>(null);

	/* Who Sift can already identify (`KnownList`), searched by the box above the list. */
	let lookingFor = $state('');
	const knownList = new KnownList();
	const readKnown = () => knownList.read(lookingFor.trim());
	/* How many the list is folded under, or 0 for a list drawn open: set by the first read with
	   nothing typed, and kept, so a search never folds the box being typed in. */
	let foldKnown = $state<number | null>(null);
	$effect(() => {
		if (foldKnown !== null || !knownList.loaded || lookingFor.trim()) return;
		foldKnown = knownList.total >= COPY.lists.foldAt ? knownList.total : 0;
	});

	/* Starter pictures: counted before the press, which asks a stash-box for each. */
	let starterPeople = $state<number | null>(null);
	/* Who they are, by name, so the count can be checked as people before the press. */
	let starterWho = $state<{ id: string; name: string }[]>([]);
	let startingStarters = $state(false);

	async function readStarters() {
		try {
			const offer = await startersOffer();
			starterPeople = offer.people;
			starterWho = offer.who ?? [];
		} catch {
			starterPeople = null;
			starterWho = [];
		}
	}

	async function addStarters() {
		if (startingStarters) return;
		startingStarters = true;
		try {
			const queued = await useStarters();
			toasts.show(COPY.starters.started(queued.people), { tone: 'success' });
			await readStarters();
		} catch {
			toasts.show(COPY.starters.failed, { tone: 'error' });
		} finally {
			startingStarters = false;
		}
	}

	async function takeInPack() {
		if (!packFile || importing) return;
		importing = true;
		packError = null;
		imported = null;
		try {
			imported = await importPack(packFile);
			await readKnown();
			waitingRead += 1;
		} catch (error) {
			// A 400 is the file's own refusal, written to be shown: another face model, another
			// version, damaged, or not one of these files at all.
			packError =
				error instanceof ApiError && error.status === 400
					? error.detail || COPY.pack.notOne
					: COPY.pack.couldNotAdd;
		} finally {
			importing = false;
		}
	}

	/* Who the export carries: the people Sift can recognize who have a page of their own and
	   faces somebody confirmed. */
	let chooser = $state<ReturnType<typeof ExportPeopleSheet> | null>(null);
	/* Bumped after an import, so the list of who is waiting for a matching face is read again. */
	let waitingRead = $state(0);
	/* How many people waiting for a matching face the file carries as their own, the server's
	   count; null until read, and while the list could not be read. */
	let waitingCarried = $state<number | null>(null);
	let waitingFailed = $state(false);
	function waitingSaid(answer: WaitingFingerprints | null) {
		waitingFailed = answer === null;
		waitingCarried = answer === null ? null : (answer.exportable ?? 0);
	}
	/* How many the file would carry. A person known by starter pictures alone has nothing of their
	   own to export, and one kept local or out of swaps is refused, as a swap refuses them. */
	const shareable = $derived(knownList.shareable);
	const exportable = $derived(knownList.loaded && shareable + (waitingCarried ?? 0) > 0);

	/* A folder import that ends changes both lists the export row counts. */
	let importSeen = folderImport.outcome;
	$effect(() => {
		const outcome = folderImport.outcome;
		if (outcome === importSeen) return;
		importSeen = outcome;
		if (outcome === null) return;
		void readKnown();
		waitingRead += 1;
	});
	/* Off by default each time: the pictures are small crops of real faces, and only somebody
	   who chose to send them should. */
	let includePictures = $state(false);

	type LibrariesView = components['schemas']['LibrariesView'];

	/* The library's own name for the saved file, so two libraries' exports never share one. */
	async function libraryName(): Promise<string> {
		try {
			const listed = await api.get<LibrariesView>('/libraries');
			return listed.libraries.find((one) => one.current)?.name || 'Sift';
		} catch {
			return 'Sift';
		}
	}

	/* No names sent is everybody, so the row's own press sends none and the sheet sends its
	   lists. */
	async function sendOutPack(personIds: string[] = [], entryIds: string[] = []) {
		packError = null;
		try {
			const library = await libraryName();
			const bytes = await exportPack(library, { personIds, entryIds, includePictures });
			// An anchor and an object URL: the plain way to hand a file to the browser, and one
			// that works over plain http where the fancier APIs are simply absent.
			const url = URL.createObjectURL(bytes);
			const link = document.createElement('a');
			link.href = url;
			link.download = COPY.pack.fileName(library, stampForAFileName(new Date()).split(' ')[0]);
			link.click();
			URL.revokeObjectURL(url);
		} catch (error) {
			packError = (error instanceof ApiError && error.detail) || COPY.pack.couldNotSave;
		}
	}

	onMount(() => {
		void readKnown();
		void readStarters();
	});
</script>

<!--
	The lists this section owns: who Sift can recognize, and the two ways to teach it many in one go.
-->
<!-- A count in the people list: the figure, or a quiet dash read out as none. -->
{#snippet tally(count: number)}
	{#if count > 0}
		<span class="count">{counted(count)}</span>
	{:else}
		<span class="none" aria-hidden="true">{NONE}</span><span class="unseen">none</span>
	{/if}
{/snippet}

<!-- The list of who Sift can recognize: its search box, the table and its pager. -->
{#snippet known()}
	<div class="stack">
		<NarrowBox
			label="Search people Sift can recognize"
			bind:value={lookingFor}
			oninput={() => void readKnown()}
		/>

		{#if knownList.declined}
			<Empty scope="block">{knownList.declined}</Empty>
		{:else if !knownList.loaded}
			<Problem message="Couldn't load this list." />
		{:else if knownList.people.length === 0}
			<Empty scope="block">
				{lookingFor.trim()
					? `No one matches "${lookingFor.trim()}".`
					: 'No one yet. Add people from a file or confirm a face, and the person appears here.'}
			</Empty>
		{:else}
			<p class="quiet small">
				{knownList.total}
				{knownList.total === 1 ? 'person' : 'people'}.
			</p>
			<!--
				The name goes to that person's own page. Reading this list is almost always
				followed by wanting to look at somebody in it, and a name that is only text makes
				that a search somewhere else.
			-->
			<!--
				A table: the name, then each count in a column of its own under a heading that says
				what it counts, right-aligned, and a quiet dash where there is none.
			-->
			<!-- A page of the list on the pane itself, never a scroll inside the pane's scroll: the
			     pager below turns the page. The list stands on the pane's edges by its own option. -->
			<DataRows
				items={knownList.onPage}
				key={(person: KnownPerson) => person.id || person.name}
				label={COPY.lists.people.name}
				columns={KNOWN_COLUMNS}
				edges
			>
				{#snippet row(person: KnownPerson)}
					<DataRow compact cells={{ who, faces, starters }} />
					{#snippet who()}
						{#if person.id}
							<a class="who" href="/people/{person.id}">{person.name}</a>
						{:else}
							<span class="who pageless">{person.name}</span>
						{/if}
						<!-- Created from facial fingerprints: the file or folder, as their
						     History line names it. -->
						{#if person.from_fingerprints}
							<span class="came-from">
								{COPY.fromFingerprints(person.from_fingerprints)}
							</span>
						{/if}
					{/snippet}
					{#snippet faces()}{@render tally(person.faces)}{/snippet}
					{#snippet starters()}{@render tally(person.starters)}{/snippet}
				{/snippet}
			</DataRows>
			{#if knownList.paged}<Pager {...knownList.pager} />{/if}
		{/if}
	</div>
{/snippet}

<SettingGroup id="faces.people" heading={COPY.lists.people.name} help={COPY.lists.people.help}>
	<!-- What the Confirmed faces column counts, under the group's line rather than the table. -->
	<MoreAbout text={COPY.lists.confirmed} />
	<!-- A long list is folded with its count, so the pane opens short. Decided on the first
	     unfiltered read, so typing in its search box never folds it away. -->
	{#if foldKnown}
		<Fold summary={COPY.lists.showAll(foldKnown)}>{@render known()}</Fold>
	{:else}
		{@render known()}
	{/if}
	<!-- The starter pictures are about who Sift can recognize, so their row closes this
	     group rather than opening a group of its own with no heading. -->
	{#if starterPeople !== null}
		<ActionRow
			id="faces.starters"
			label={COPY.starters.label(starterPeople)}
			help={starterPeople > 0 ? COPY.starters.help : COPY.starters.none}
			action={COPY.starters.action}
			busy={startingStarters}
			disabled={starterPeople === 0}
			onclick={() => void addStarters()}
		>
			{#if starterPeople > 0}<MoreAbout text={COPY.starters.more} />{/if}
			<!-- Which People the count is: each name opens that person, so the press can be
			     checked before it reaches out to a stash-box for every one of them. -->
			{#if starterWho.length > 0}
				<Fold summary={COPY.starters.who(starterWho.length)} id="faces.starters.who">
					<div class="known-box">
						<Scroller>
							<ul class="starter-names">
								{#each starterWho as person (person.id)}
									<li><a class="who" href="/people/{person.id}">{person.name}</a></li>
								{/each}
							</ul>
						</Scroller>
					</div>
				</Fold>
			{/if}
		</ActionRow>
	{/if}
</SettingGroup>

<!-- Held by a file or a folder and matched by no face yet. See `WaitingForAFace`. -->
<WaitingForAFace
	{enabled}
	read={waitingRead}
	onchanged={() => void readKnown()}
	onread={waitingSaid}
/>

<SettingGroup id="faces.packs" heading={COPY.lists.packs.name} help={COPY.lists.packs.help}>
	<!-- Taking a file in, one row: choosing the file is the press. -->
	<LabelledRow
		id="faces.pack-import"
		label={COPY.pack.import}
		help={COPY.pack.importHelp}
		disclosure={COPY.pack.importMore}
	>
		{#snippet foot()}
			{#if imported}
				<!-- What was taken in, and nothing about who: the pass that follows decides that by
				     face and says so in History, so this line names nobody and asks nothing. -->
				<p class="status ready">{packSaid(imported)}</p>
				{#if !imported.recognizing}
					<!-- Taken in with recognition off: kept, and nothing recognized until it is on. -->
					<p class="small">
						{COPY.pack.waitsForSwitch[0]}<SettingLink section="faces" setting={ENABLED_KEY}>
							{consentEntry?.label ?? ENABLED_KEY}
						</SettingLink>{COPY.pack.waitsForSwitch[1]}
					</p>
				{/if}
			{/if}
			<Problem message={packError} />
		{/snippet}
		<ChooseFile
			accept=".zip,application/zip"
			label={COPY.pack.import}
			icon="upload"
			busy={importing}
			disabled={importing}
			onchoose={(file) => {
				packFile = file;
				imported = null;
				void takeInPack();
			}}
		>
			{importing ? COPY.pack.busy : COPY.pack.importAction}
		</ChooseFile>
	</LabelledRow>
	<!-- Each file taken in, with its Remove: what it brought goes, and History puts it back. -->
	<InstalledPacks
		read={waitingRead}
		onchanged={() => {
			void readKnown();
			waitingRead += 1;
		}}
	/>
	<!-- The registered setting's own row, worded by the registry: saved, and turning it on
	     queues the pass over the facial fingerprints already held. -->
	{#if peopleFromFiles}
		<SettingRow
			entry={peopleFromFiles}
			value={peopleFromFiles.value}
			onchange={(next: unknown) => void save(PEOPLE_FROM_FILES_KEY, next)}
		/>
	{/if}
	<!-- Everyone goes in; the trailing half opens the sheet that leaves people out. -->
	<ActionRow
		id="faces.pack-export"
		label={COPY.pack.export}
		help={COPY.pack.exportHelp}
		action={COPY.pack.exportAction}
		icon="download"
		disabled={!enabled || !exportable}
		onclick={() => void sendOutPack()}
		trailingIcon="checklist"
		trailingLabel={COPY.pack.choose}
		ontrailing={() => void chooser?.choose()}
	>
		<!-- Always one line: who the file carries, or why there is no file to save. -->
		{#if !enabled}
			<p class="status">
				{COPY.pack.exportNeedsSwitch[0]}<SettingLink section="faces" setting={ENABLED_KEY}>
					{consentEntry?.label ?? ENABLED_KEY}
				</SettingLink>{COPY.pack.exportNeedsSwitch[1]}
			</p>
		{:else if knownList.failed || waitingFailed}
			<p class="status">{COPY.pack.couldNotRead}</p>
		{:else if knownList.loaded && waitingCarried !== null && !lookingFor.trim()}
			<p class="status">{COPY.pack.known(shareable, waitingCarried)}</p>
		{/if}
	</ActionRow>
	<!-- Off by default, and says what it is for: the numbers only one face model can read. -->
	<LabelledRow
		id="faces.pack-pictures"
		label={COPY.pack.pictures}
		help={COPY.pack.picturesHelp}
		disclosure={COPY.pack.picturesMore}
	>
		<Switch
			label={COPY.pack.pictures}
			checked={includePictures}
			onCheckedChange={(on: boolean) => (includePictures = on)}
		/>
	</LabelledRow>
</SettingGroup>

<ExportPeopleSheet
	bind:this={chooser}
	onsend={(personIds: string[], entryIds: string[]) => void sendOutPack(personIds, entryIds)}
	onproblem={(message: string | null) => (packError = message)}
/>

<SettingGroup id="faces.folder" heading={COPY.lists.folder.name} help={COPY.lists.folder.help}>
	<!-- One row: choosing the folder is the press, and the row follows the task Sift runs
	     to read it. See `FolderImportRow`. -->
	<FolderImportRow
		id="faces.folder-import"
		label={COPY.folder.import}
		help={COPY.folder.importHelp}
		more={COPY.folder.importMore}
		action={COPY.folder.importAction}
		busy={COPY.folder.busy}
	/>
</SettingGroup>

<style>
	/* No wrapper and no gap over the groups: in ordinary block flow the space each group leaves
	   under itself collapses with the room above the next group's heading, as on every pane. */
	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.small {
		font: var(--text-body-sm);
	}

	.status {
		margin: 0;
		color: var(--sift-ink-3);
	}

	.status.ready {
		color: var(--sift-ink);
	}

	.who {
		color: var(--sift-ink);
		text-decoration: none;
	}

	a.who:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}

	a.who:focus-visible {
		border-radius: var(--radius-sm);
	}

	/* Somebody Sift identifies who has no page to send you to. */
	.who.pageless {
		color: var(--sift-ink-3);
	}

	.count {
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
	}

	.none {
		color: var(--sift-ink-3);
	}

	/* The cap goes on the box that scrolls, drawn by the shared region, hence `:global`. */
	.known-box :global(.scroll-root) {
		max-block-size: var(--settings-list-cap);
	}

	/* The names the starters are for, one to a line, as the table's names read. */
	.starter-names {
		margin: 0;
		padding: 0;
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		font: var(--text-body);
	}

	/* Where a person created from facial fingerprints came from, quieter than the name it follows. */
	.came-from {
		display: block;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
