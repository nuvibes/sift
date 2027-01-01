<script lang="ts">
	/* LIVE: nothing moves it (the library's name is read at each export and never kept) */
	import { onMount } from 'svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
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
	import FingerprintSubscriptions from './FingerprintSubscriptions.svelte';
	import ExportPeopleSheet from './ExportPeopleSheet.svelte';
	import { stampForAFileName } from '$lib/shell/when';
	import { GREYED } from '$lib/tips/greyed';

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

	const KNOWN_COLUMNS: readonly Column[] = [
		{ id: 'who', width: 'minmax(0, 1fr)' },
		{ id: 'faces', label: 'Faces learned from', width: '9rem', align: 'end' },
		{ id: 'starters', label: 'Starters', width: '6rem', align: 'end' }
	];
	const NONE = '\u2014';

	let packFile = $state<File | null>(null);
	const PEOPLE_FROM_FILES_KEY = 'faces.people_from_files';
	const peopleFromFiles = $derived(entries.get(PEOPLE_FROM_FILES_KEY));

	let importing = $state(false);
	let imported = $state<PackImported | null>(null);

	const RECOGNIZING_STARTED = ' Sift is now looking for these People in your library.';

	function packSaid(done: PackImported): string {
		if (done.added === 0) return 'You already have every face in this file.';
		const faces = `${counted(done.added)} ${done.added === 1 ? 'face' : 'faces'}`;
		const who = `${counted(done.people)} ${done.people === 1 ? 'Person' : 'People'}`;
		return `Imported ${faces} of ${who}.${done.recognizing ? RECOGNIZING_STARTED : ''}`;
	}
	let packError = $state<string | null>(null);

	let lookingFor = $state('');
	const knownList = new KnownList();
	const readKnown = () => knownList.read(lookingFor.trim());

	let starterPeople = $state<number | null>(null);
	let starterWho = $state<{ id: string; name: string }[]>([]);
	let startingStarters = $state(false);
	const starterSteps = new FirstFew(() => starterWho.length);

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
			packError =
				error instanceof ApiError && error.status === 400
					? error.detail || COPY.pack.notOne
					: COPY.pack.couldNotAdd;
		} finally {
			importing = false;
		}
	}

	let chooser = $state<ReturnType<typeof ExportPeopleSheet> | null>(null);
	let waitingRead = $state(0);
	let waitingCarried = $state<number | null>(null);
	let waitingFailed = $state(false);
	function waitingSaid(answer: WaitingFingerprints | null) {
		waitingFailed = answer === null;
		waitingCarried = answer === null ? null : (answer.exportable ?? 0);
	}
	const shareable = $derived(knownList.shareable);
	const exportable = $derived(knownList.loaded && shareable + (waitingCarried ?? 0) > 0);

	let importSeen = folderImport.outcome;
	$effect(() => {
		const outcome = folderImport.outcome;
		if (outcome === importSeen) return;
		importSeen = outcome;
		if (outcome === null) return;
		void readKnown();
		waitingRead += 1;
	});
	let includePictures = $state(false);

	type LibrariesView = components['schemas']['LibrariesView'];

	async function libraryName(): Promise<string> {
		try {
			const listed = await api.get<LibrariesView>('/libraries');
			return listed.libraries.find((one) => one.current)?.name || 'Sift';
		} catch {
			return 'Sift';
		}
	}

	async function sendOutPack(personIds: string[] = [], entryIds: string[] = []) {
		packError = null;
		try {
			const library = await libraryName();
			const bytes = await exportPack(library, { personIds, entryIds, includePictures });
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

{#snippet tally(count: number)}
	{#if count > 0}
		<span class="count">{counted(count)}</span>
	{:else}
		<span class="none" aria-hidden="true">{NONE}</span><span class="unseen">none</span>
	{/if}
{/snippet}

{#snippet known()}
	<div class="stack">
		<NarrowBox
			label="Search People Sift can recognize"
			bind:value={lookingFor}
			oninput={() => void readKnown()}
		/>

		{#if knownList.declined}
			<Empty scope="block">{knownList.declined}</Empty>
		{:else if knownList.failed}
			<Problem message="Sift couldn't load this list." />
		{:else if !knownList.loaded}
			<Loading scope="part"><RowSkeleton edges rows={8} lines={1} ends={['figure']} /></Loading>
		{:else if knownList.people.length === 0}
			<Empty scope="block">
				{lookingFor.trim()
					? `No one matches "${lookingFor.trim()}".`
					: 'Nobody yet. Add People from a file or confirm a face.'}
			</Empty>
		{:else}
			<p class="quiet small">
				{knownList.total}
				{knownList.total === 1 ? 'Person' : 'People'}.
			</p>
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
			<ShowMore of={knownList.steps} noun={COPY.lists.noun} />
		{/if}
	</div>
{/snippet}

<SettingGroup
	id="faces.people"
	heading={COPY.lists.people.name}
	help={COPY.lists.people.help}
	more={COPY.lists.learnedFrom}
>
	{@render known()}
	{#if starterPeople !== null}
		<ActionRow
			id="faces.starters"
			label={COPY.starters.label(starterPeople)}
			help={starterPeople > 0 ? COPY.starters.help : COPY.starters.none}
			action={COPY.starters.action}
			busy={startingStarters}
			disabled={starterPeople === 0}
			why={starterPeople === 0 ? COPY.starters.none : ''}
			disclosure={starterPeople > 0 ? COPY.starters.more : undefined}
			onclick={() => void addStarters()}
		>
			{#if starterWho.length > 0}
				<div id="faces.starters.who">
					<ul class="starter-names">
						{#each starterSteps.of(starterWho) as person (person.id)}
							<li><a class="who" href="/people/{person.id}">{person.name}</a></li>
						{/each}
					</ul>
					<ShowMore of={starterSteps} noun={COPY.lists.noun} />
				</div>
			{/if}
		</ActionRow>
	{/if}
</SettingGroup>

<WaitingForAFace
	{enabled}
	read={waitingRead}
	onchanged={() => void readKnown()}
	onread={waitingSaid}
/>

<SettingGroup id="faces.packs" heading={COPY.lists.packs.name} help={COPY.lists.packs.help}>
	<LabelledRow
		id="faces.pack-import"
		label={COPY.pack.import}
		help={COPY.pack.importHelp}
		disclosure={COPY.pack.importMore}
	>
		{#snippet foot()}
			{#if imported}
				<p class="status ready">{packSaid(imported)}</p>
				{#if !imported.recognizing}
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
	<InstalledPacks
		read={waitingRead}
		onchanged={() => {
			void readKnown();
			waitingRead += 1;
		}}
	/>
	<FingerprintSubscriptions
		{enabled}
		switchLabel={consentEntry?.label ?? ENABLED_KEY}
		onchanged={() => {
			void readKnown();
			waitingRead += 1;
		}}
	/>
	{#if peopleFromFiles}
		<SettingRow
			entry={peopleFromFiles}
			value={peopleFromFiles.value}
			onchange={(next: unknown) => void save(PEOPLE_FROM_FILES_KEY, next)}
		/>
	{/if}
	<ActionRow
		id="faces.pack-export"
		label={COPY.pack.export}
		help={COPY.pack.exportHelp}
		action={COPY.pack.exportAction}
		icon="download"
		disabled={!enabled || !exportable}
		why={enabled ? (knownList.loaded && !exportable ? GREYED.noOneToExport : '') : GREYED.facesOff}
		onclick={() => void sendOutPack()}
		trailingIcon="checklist"
		trailingLabel={COPY.pack.choose}
		ontrailing={() => void chooser?.choose()}
	>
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

	.starter-names {
		margin: 0;
		padding: 0;
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		font: var(--text-body);
	}

	.came-from {
		display: block;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
