<script lang="ts">
	import { counted, filesSaid, withCopies } from '$lib/entity/entity-counts';
	/* Files that look alike, gathered into groups with the one Sift would keep marked: the rule
	 * proposes, a person skims and confirms a page. The rule is a server setting; nothing is
	 * deleted
	 * without a confirm naming the count and the bytes. */
	import {
		Button,
		Chip,
		ConfirmDialog,
		Empty,
		Note,
		Pressable,
		Problem,
		Select,
		Hint
	} from '$lib/components/common';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import DialUnread from '$lib/components/organize/DialUnread.svelte';
	import NumberInput from '$lib/components/common/NumberInput.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import Icon from '$lib/components/Icon.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import FileName from '$lib/components/organize/FileName.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import PanelBar from '$lib/components/organize/PanelBar.svelte';
	import { page as address } from '$app/state';
	import { revealAnchored } from '$lib/organize/anchor';
	import { chainHref } from '$lib/organize/addresses';
	import { openAsset } from '$lib/player/asset-view';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import CountedFiles from '$lib/components/organize/CountedFiles.svelte';
	import { eachOnce, keptIn } from '$lib/components/organize/counted-files';
	import NotDeletedList from '$lib/components/organize/NotDeletedList.svelte';
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import { NotDeleted } from '$lib/organize/not-deleted.svelte';
	import { leftOutWall } from '$lib/library/left-out';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging, scrollParent } from '$lib/grid/cards.svelte';
	import { libraryChanges, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { answered, decided } from '$lib/organize/organize.svelte';
	import { filesNamed, place, type ToastWords } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { settingsPath } from '$lib/settings-ui/sections';
	import LastRun from '$lib/jobs/LastRun.svelte';
	import type { RunWords } from '$lib/jobs/last-run';
	import { saveSettings, refusalOf } from '$lib/settings-ui/settings';
	import {
		Maintenance,
		UNCOMPARED,
		describeCloseness,
		keyOf,
		formatBytes,
		formatDimensions,
		formatDuration,
		type Group,
		type Marked,
		type Outcome,
		type GroupFile
	} from '$lib/settings-ui/maintenance-state.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const view = new Maintenance();

	/* The comparison's last run, from its row on Tasks. */
	const DUPLICATES_TASK = 'duplicates';
	const COMPARED: RunWords = {
		ran: (when) => `Sift last compared your files ${when}.`,
		failed: (when) => `The last comparison stopped with a problem ${when}.`,
		canceled: (when) => `The last comparison was stopped ${when}.`
	};

	/* The three dials this screen owns, read together with the pile they govern; still settings,
	 * saved through the same endpoint and heard from other windows. */
	const KEEP_SETTING = 'dedup.keep';
	const LEVEL_SETTING = 'dedup.level';
	const GAP_SETTING = 'dedup.max_duration_gap_seconds';

	let problem = $state<string | undefined>(undefined);
	const stayed = new NotDeleted();

	/* The server's page size: a group's height varies, so there is no row to measure. */
	const PAGE = 24;

	/* Paged as every Organize list, the page in the address by a row (`from`, `near`), so a queue
	 * that empties still has a page to return to. */
	const paging = new CardPaging(PAGE);
	const path = address.url.pathname;
	let arriving = true;

	/*
	 * The filter to unsettled groups lives in the address, since it decides which list `from` is
	 * in.
	 */
	const NARROW = 'show';
	const NEEDS_YOU = 'needs-you';
	const needsYou = $derived(address.url.searchParams.get(NARROW) === NEEDS_YOU);
	let confirmOpen = $state(false);
	/* What the delete being asked about is of, as it stood at the press: the list can be read again
	 * under the question, which forgets the marks, and the answer is to what the question named. */
	let deleting = $state.raw<Marked[]>([]);
	/* Whether that is one group's own press, or the page's. */
	let deletingOne = $state(false);
	let dismissing = $state<Group | null>(null);
	let dismissOpen = $state(false);
	/* Which of its files are not on the disk, as the question was asked; null where unknown. */
	let dismissGone = $state.raw<string[] | null>([]);
	let carryOpen = $state(false);

	/* The panel's own element, so a page turn scrolls back to the top. */
	let panel = $state<HTMLElement | null>(null);

	/** Where the pager goes: the frame's foot, drawn by the route. See `PagerProps`. */
	let { onpaging }: { onpaging?: OnPaging } = $props();
	$effect(() => {
		onpaging?.(paging.asPager(view.groups.length, view.summary.total, 'groups'));
	});
	let left = false;
	onDestroy(() => {
		left = true;
		onpaging?.(null);
	});

	$effect(() => {
		void paging.offset;
		if (!panel) return;
		const box = scrollParent(panel);
		// jsdom has no `scrollTo`.
		if (typeof box.scrollTo === 'function') box.scrollTo({ top: 0 });
	});

	/** The page on screen, its start written to the address only once it landed. */
	async function load(): Promise<void> {
		if (!(await view.fillGroups(paging, needsYou))) return;
		const first = view.groups[0];
		rememberAnchor(address.url, path, first ? keyOf(first) : null, paging.offset);
	}

	/* A page turned or the filter moved; the address's anchor is honoured once, a new filter starts at
	   the top. */
	let narrowedAt: boolean | null = null;
	$effect(() => {
		void paging.offset;
		void paging.size;
		const narrowed = needsYou;
		if (arriving) {
			arriving = false;
			narrowedAt = narrowed;
			// UNTRACKED: this effect's own answer writes the address. See `IdentifiedPanel`.
			paging.arrive(untrack(() => anchorIn(address.url)));
		} else if (narrowed !== narrowedAt) {
			narrowedAt = narrowed;
			// A page other than the first is moved to the first, and that move is what reads it.
			if (untrack(() => paging.restart())) return;
		}
		untrack(() => void load());
	});

	/* And on any library change or dial moved anywhere, through the settings endpoint's own bell, at
	   the same place. */
	whenChanged(libraryChanges, () => void load());
	whenChanged(settingChanges, () => void load());

	/* And what could be carried across copies, read once beside the list. */
	$effect(() => {
		void libraryChanges.generation;
		void settingChanges.generation;
		untrack(() => void view.loadCarry());
	});

	/** Read again after a verb: from the front when the question or page moved, else in place. */
	async function reread(fromTheFront: boolean): Promise<void> {
		// A move to the front is itself what reads the page.
		if (fromTheFront && paging.restart()) return;
		await load();
	}

	/** The queue, filtered to what no rule could settle or not: a new address, with no anchor. */
	function narrowTo(on: boolean): void {
		void goto(on ? `${path}?${NARROW}=${NEEDS_YOU}` : path, { reset: false });
	}

	/* Arrived pointing at one group from the board (`_group_anchor`); once per fragment. */
	let revealed = '';

	$effect(() => {
		const wanted = address.url.hash.slice(1);
		if (!wanted || wanted === revealed || view.groups.length === 0) return;
		if (revealAnchored(wanted)) revealed = wanted;
	});

	/* A closer look: `openAsset` over this screen, Next and Previous stepping through the group. */
	function look(group: Group, file: GroupFile) {
		openAsset(
			file.id,
			group.files.map((one) => ({ id: one.id, runs: one.media_type !== 'image' }))
		);
	}

	/** A file's name in a sentence: its original name, or a short id, never nothing. */
	function nameOf(file: GroupFile): string {
		return file.original_filename || `the file with the ID ending ${file.id.slice(-6)}`;
	}

	/** How many copies of these files are on the disk: every one of them goes with its file. */
	const copiesIn = (files: GroupFile[]) =>
		files.reduce((total, one) => total + (one.copies ?? 1), 0);

	/** What deleting these files would free, every copy counted; unknown sizes count as nothing. */
	const freedBy = (files: GroupFile[]) =>
		files.reduce((total, one) => total + (one.size_bytes ?? 0) * (one.copies ?? 1), 0);

	/** The line over each group: how many files, how many would go, and what that frees. */
	function shapeOf(group: Group): string {
		const files = `${counted(group.files.length)} files`;
		if (group.too_big) return `${files} chained together`;
		const keep = view.keeperOf(group);
		if (keep === null) return `${files}, and no rule could choose between them`;
		const going = group.files.filter((one) => one.id !== keep);
		const copies = copiesIn(going);
		const gone = copies > going.length ? `${counted(copies)} copies` : counted(going.length);
		return `${files}, ${gone} would be deleted, frees ${formatBytes(freedBy(going))}`;
	}

	/* Move a dial: save it and read from the start, as a dial changes what a group is; announced so
	 * the board and the next tab recount. */
	async function moveDial(key: string, value: string | number) {
		try {
			await saveSettings({ [key]: value });
			problem = undefined;
			await reread(true);
			answered.changed();
		} catch (error) {
			problem = refusalOf(error);
		}
	}

	/** These files as a toast names them, each a link. */
	const linked = (files: GroupFile[]) => filesNamed(named(files));

	/** Ask about deleting the other copies: of this group, or of every marked one on the page. */
	function askToDelete(group: Group | null) {
		deletingOne = group !== null;
		deleting = group ? [view.markedIn(group)] : view.marked;
		confirmOpen = true;
	}

	/** The file a group keeps, by name. */
	function keptName({ group, keep }: Marked): string {
		const kept = group.files.find((one) => one.id === keep);
		return kept ? nameOf(kept) : '';
	}

	/** What a confirm did: the files by name only where every one of them went as asked. */
	function deletedSaid(
		{ removed, copies }: Outcome,
		kept: GroupFile[],
		going: GroupFile[]
	): ToastWords {
		if (removed !== going.length) {
			const some = `${counted(removed)} of ${filesSaid(going.length)}`;
			return `Permanently deleted ${withCopies(some, removed, copies)} from your disk`;
		}
		const files = going.length === 1 ? nameOf(going[0]) : filesSaid(going.length);
		const gone = withCopies(files, removed, copies);
		return ['Kept ', ...linked(kept), `, and permanently deleted ${gone} from your disk`];
	}

	const named = (files: GroupFile[]) => files.map((one) => ({ id: one.id, name: nameOf(one) }));

	async function doConfirm() {
		const marked = deleting;
		const going = eachOnce(view.goingFrom(marked));
		const kept = keptIn(marked);
		const outcome = await view.confirmMarked(marked);
		const missing = kept.filter((one) => outcome.keptMissing.includes(one.id));
		const leftAlone = [missingMessage(missing), movedMessage(outcome.unknown)].filter(Boolean);
		problem = outcome.problem ?? (leftAlone.join(' ') || undefined);
		const refused = new Set(outcome.refusedFiles);
		stayed.keep(
			going
				.filter((one) => refused.has(one.id))
				.map((one) => ({ id: one.id, name: nameOf(one), where: one.where }))
		);
		if (outcome.removed > 0) toasts.show(deletedSaid(outcome, kept, going), { tone: 'success' });
		// The same page: the groups after it have moved up into its place.
		await reread(false);
		answered.changed();
	}

	/** Ask about keeping all of a group, once it is known which of its files are on the disk. */
	async function askToKeepAll(group: Group) {
		const gone = await view.missingFrom(group);
		if (left) return;
		[dismissing, dismissGone] = [group, gone];
		dismissOpen = true;
	}

	/** The files of the group being kept that are on the disk: only those are said to be kept. */
	const keeping = $derived(
		(dismissing?.files ?? []).filter((one) => dismissGone !== null && !dismissGone.includes(one.id))
	);

	const keepAllSays = $derived.by(() => {
		if (!dismissing) return '';
		const { files } = dismissing;
		const never = 'suggest them as duplicates again, even after another scan.';
		if (dismissGone === null)
			return `Sift won't suggest these ${filesSaid(files.length)} as duplicates again, even after another scan.`;
		const gone = files.filter((one) => !keeping.includes(one));
		if (gone.length === 0)
			return `All ${counted(files.length)} files are kept, and Sift won't ${never}`;
		const missing =
			gone.length === 1
				? `${nameOf(gone[0])} isn't on your disk.`
				: `${counted(gone.length)} files aren't on your disk.`;
		if (keeping.length === 0) return `${missing} Sift won't ${never}`;
		const kept =
			keeping.length === 1
				? `The other file, ${nameOf(keeping[0])}, is kept`
				: `The other ${filesSaid(keeping.length)} are kept`;
		return `${missing} ${kept}, and Sift won't ${never}`;
	});

	async function doDismiss() {
		if (!dismissing) return;
		const files = keeping;
		const was = paging.offset;
		const alone = was > 0 && view.groups.length === 1;
		const narrowed = needsYou;
		const outcome = await view.dismissGroup(dismissing);
		stayed.forget();
		problem = outcome.problem ?? movedMessage(outcome.unknown);
		if (outcome.settled > 0) {
			const said =
				files.length > 0
					? ['Kept ', ...linked(files), ". Sift won't suggest them as duplicates again."]
					: ["Sift won't suggest those files as duplicates again."];
			decided(said, outcome.decision, {
				after: async () => {
					// Somebody who left, or moved the filter since, stays where they are.
					if (left || needsYou !== narrowed) return;
					// A page's only group took the page with it: back to that page from the one before.
					const before = was - paging.offset;
					if (alone && before > 0 && before <= paging.size) paging.goTo(was, was + 1);
					else await load();
				}
			});
		} else answered.changed();
		// The same page: one group left it and the rest are still somebody's decision.
		await reread(false);
	}

	/** Copy details from a copy that looks the same; nothing deleted, each write undoable. */
	async function doCarry() {
		const outcome = await view.carryEverywhere();
		problem = typeof outcome === 'string' ? outcome : undefined;
		if (typeof outcome === 'string') return;
		answered.changed();
		if (outcome.files === 0) return;
		toasts.show(
			[
				`Copied details to ${outcome.files === 1 ? 'one duplicate' : `${counted(outcome.files)} duplicates`}. See and undo ${outcome.files === 1 ? 'it' : 'each one'} in `,
				place('History', settingsPath({ section: 'tasks', key: 'activity.decisions' }))
			],
			{ tone: 'success' }
		);
	}

	/** What to say when a file to keep is not on the disk. A scan finds one that was moved; Keep
	 * all answers for one that is gone, which a scan alone leaves on the list. */
	function missingMessage(missing: GroupFile[]): string | undefined {
		if (missing.length === 0) return undefined;
		return missing.length === 1
			? `The file to keep, ${nameOf(missing[0])}, isn't on your disk, so nothing in its group was deleted. If the file was moved, scan its new folder in Browse, or choose Keep all to take the group off this list.`
			: `${counted(missing.length)} files to keep aren't on your disk, so nothing in their groups was deleted. If the files were moved, scan their new folders in Browse, or choose Keep all to take each group off this list.`;
	}

	/** What to say when a group had moved: not silence. */
	function movedMessage(unknown: number): string | undefined {
		if (unknown === 0) return undefined;
		return unknown === 1
			? '1 group had already changed and was left alone.'
			: `${counted(unknown)} groups had already changed and were left alone.`;
	}

	/** How many pairs the closeness setting is holding back, if any. */
	const hidden = $derived(Math.max(0, view.summary.pendingTotal - view.summary.matching));

	const chooser = $derived(view.summary.rules.map((one) => ({ value: one.key, label: one.label })));

	const closeness = $derived(
		view.summary.levels.map((one) => ({ value: one.key, label: one.label }))
	);

	/* The choices come with the first read of the groups, so neither dial is ready before it. */
	const keepUnread = $derived(chooser.length === 0);
	const alikeUnread = $derived(closeness.length === 0);

	/* The sentence over the list carries the counts; the buttons are verbs with none. */
	const standing = $derived.by(() => {
		if (!view.loaded) return '';
		const groups = `${counted(view.summary.total)} ${view.summary.total === 1 ? 'group' : 'groups'}`;
		const needs =
			view.summary.needsYou > 0
				? ` ${counted(view.summary.needsYou)} ${view.summary.needsYou === 1 ? 'needs' : 'need'} your input.`
				: '';
		const carry =
			view.carry.files > 0
				? ` ${counted(view.carry.files)} ${view.carry.files === 1 ? 'duplicate' : 'duplicates'} can take the details of a copy that looks the same.`
				: '';
		// With no group there is nothing chosen to speak of: the empty list says so by itself.
		if (view.summary.total === 0) return `${needs}${carry}`.trim();
		return `${groups}. Sift chose the copy to keep in ${counted(view.summary.total - view.summary.needsYou)} of them.${needs}${carry}`;
	});

	const consequence = $derived.by(() => {
		const going = view.goingFrom(deleting);
		if (going.length === 0) return '';
		const bytes = freedBy(going);
		const copies = copiesIn(going);
		if (deletingOne) {
			const files = going.length === 1 ? nameOf(going[0]) : `the other ${filesSaid(going.length)}`;
			const gone = withCopies(files, going.length, copies);
			return `Sift keeps ${keptName(deleting[0])} and permanently deletes ${gone} from your disk, freeing ${formatBytes(bytes)}. This can't be undone.`;
		}
		const others = `the other ${counted(going.length)}`;
		const gone = withCopies(
			copies > going.length ? `the other ${filesSaid(going.length)}` : others,
			going.length,
			copies
		);
		return (
			`Across ${counted(deleting.length)} ${deleting.length === 1 ? 'group' : 'groups'}, Sift keeps ` +
			`the marked file and permanently deletes ${gone} from your disk, ` +
			`freeing ${formatBytes(bytes)}. This can't be undone.`
		);
	});
</script>

<section bind:this={panel}>
	<Problem
		failure={problem === undefined ? view.failure : null}
		message={problem ?? view.rereadProblem}
	/>
	<NotDeletedList files={stayed.files} noun="files" why="The folder may be read-only." />

	<!-- The bar over the list: the rule, the queue and the one press that settles this page. -->
	<PanelBar>
		<!-- The dials together, as they are read together. -->
		<div class="dials">
			<div class="dial">
				<span class="dial-label">Keep</span>
				{#if !view.loaded}<DialUnread />{:else}<Select
						value={view.summary.rule}
						options={chooser}
						label="Which copy to keep"
						disabled={momentary(view.busy || keepUnread)}
						onValueChange={(one) => moveDial(KEEP_SETTING, one)}
					/>{/if}
			</div>
			<div class="dial">
				<span class="dial-label">Alike</span>
				{#if !view.loaded}<DialUnread />{:else}<Select
						value={view.summary.level}
						options={closeness}
						label="How similar duplicates must be"
						disabled={momentary(view.busy || alikeUnread)}
						onValueChange={(one) => moveDial(LEVEL_SETTING, one)}
					/>{/if}
			</div>
			<div class="dial">
				<span class="dial-label">Length within</span>
				<!-- Zero means lengths are not compared, said in the setting's own word. -->
				{#if !view.loaded}<DialUnread />{:else}<NumberInput
						value={Math.round((view.summary.maxDurationGapMs ?? 0) / 1000)}
						min={0}
						max={view.summary.maxDurationGapLimit}
						unit="sec"
						automatic={view.summary.maxDurationGapWord ?? undefined}
						label="Largest difference in length"
						disabled={momentary(view.busy)}
						onchange={(seconds) => moveDial(GAP_SETTING, seconds)}
					/>{/if}
			</div>
		</div>
		<p class="standing" style:min-block-size={view.loaded ? null : '1lh'}>
			{standing}
			<LastRun task={DUPLICATES_TASK} words={COMPARED} />
		</p>
		<div class="presses">
			{#if view.summary.needsYou > 0}
				<!-- A filter, not a second screen; the words say which of the two it shows. -->
				<Button disabled={momentary(view.busy)} onclick={() => narrowTo(!needsYou)}>
					{needsYou ? 'Show all groups' : 'Show groups that need your input'}
				</Button>
			{/if}
			{#if view.carry.files > 0}
				<!--
				Copies that look the same, where one carries a person or a Site; the count is the whole
				library's.
				-->
				<Button
					icon="content_copy"
					disabled={momentary(view.busy)}
					onclick={() => (carryOpen = true)}
				>
					Copy details
				</Button>
			{/if}
			<!-- How many groups the press is about is said in the question it asks first. -->
			<Hint
				onlyWhy
				heading="Delete other copies on this page"
				sentence={view.marked.length > 0 ? '' : GREYED.noGroups}
			>
				<Button
					icon="delete"
					disabled={view.busy || view.marked.length === 0}
					onclick={() => askToDelete(null)}
				>
					Delete other copies on this page
				</Button>
			</Hint>
		</div>
	</PanelBar>

	<!--
	What the reader needs before reading an empty list, each sentence naming its population.
	-->
	<div class="standing-facts">
		{#if view.summary.awaitingFingerprint > 0}
			<Note>
				{#if view.summary.awaitingOne}
					<AssetLink id={view.summary.awaitingOne.id}>{view.summary.awaitingOne.name}</AssetLink>
					hasn't been fingerprinted yet, so the video is
				{:else}
					<strong class="data">{counted(view.summary.awaitingFingerprint)}</strong>
					{view.summary.awaitingFingerprint === 1 ? 'video has' : 'videos have'} not been fingerprinted
					yet, so
					{view.summary.awaitingFingerprint === 1 ? 'the video is' : 'the videos are'}
				{/if}
				not in this list. Sift fingerprints files in the background, and you can follow the task in Activity.
			</Note>
		{/if}
		<!--
		Files the decoder refused have no fingerprint and are counted apart; Generate retries them.
		-->

		{#if view.summary.cannotFingerprint > 0}
			<Note tone="caution">
				{#if view.uncompared}
					<AssetLink id={view.uncompared.id}>{view.uncompared.name}</AssetLink>
					can't
				{:else if view.summary.cannotFingerprint > 1}
					<!-- The count opens the wall, which says under each why it was left out. -->
					<a href={leftOutWall(UNCOMPARED)}>
						<strong class="data">{counted(view.summary.cannotFingerprint)}</strong> files
					</a>
					can't
				{:else}
					<strong class="data">1</strong> file can't
				{/if}
				be compared. Sift couldn't read
				{view.summary.cannotFingerprint === 1 ? 'its frames' : 'their frames'}, so
				{view.summary.cannotFingerprint === 1 ? 'it has' : 'they have'} no fingerprint.
			</Note>
		{/if}
		{#if hidden > 0}
			<Note>
				<strong class="data">{counted(hidden)}</strong>
				more {hidden === 1 ? 'pair is' : 'pairs are'} waiting that the Alike setting hides.
				<!-- The dial is on this panel, not in Settings. -->
				Choose a looser level for Alike above to see them immediately.
			</Note>
		{/if}
		{#if view.summary.concealed > 0}
			<Note>
				<strong class="data">{counted(view.summary.concealed)}</strong>
				{view.summary.concealed === 1 ? 'group is' : 'groups are'} in Hidden and {view.summary
					.concealed === 1
					? 'is'
					: 'are'} not shown on this page. Unlock Hidden to decide.
			</Note>
		{/if}
	</div>

	{#if view.loading && view.groups.length === 0}
		<PanelLoading of="groups" />
	{:else if !view.loaded}
		<!-- Not "nothing to review": a failed read says nothing about the library. -->
		<Problem
			failure={view.failure}
			message="Duplicates couldn't be loaded. Reload the page to try again."
		/>
	{:else if view.groups.length === 0}
		<Empty scope="block">
			{#if needsYou}
				Nothing on this page needs your input. Sift chose the copy to keep in every group.
			{:else if view.summary.pendingTotal === 0}
				Nothing to review. Sift hasn't found any duplicates it's unsure about.
			{:else}
				No duplicates match your current settings. Choose a looser level for Alike above to see
				more.
			{/if}
			<!-- For a library that existed before Sift, where the scan never ran by itself. -->
			{#snippet action()}
				<Button
					tone="ghost"
					icon="search"
					disabled={momentary(view.busy)}
					onclick={async () => (problem = await view.scanNow())}
				>
					Scan for duplicates now
				</Button>
			{/snippet}
		</Empty>
	{:else}
		<ul class="groups">
			<!-- Keyed by method and smallest file (`keyOf`), since a GIF is grouped twice. -->
			{#each view.groups as group (keyOf(group))}
				{@const keep = view.keeperOf(group)}
				<!-- Named so a board still can point at this group (`_group_anchor`). -->
				<li id="group-{keyOf(group)}">
					<DecisionCard unsettled={group.too_big}>
						<header>
							<!-- Not Badge: closeness is neither a job nor a severity. -->
							<Chip>{describeCloseness(group)}</Chip>
							<span class="shape data">{shapeOf(group)}</span>
						</header>

						{#if group.too_big}
							<!--
							A chain, not a group: its ends may look nothing alike; it opens on its
							own screen.
							-->
							<p class="chain-note">
								Each file in this chain looks like the next, but the two ends may look nothing
								alike.
								<a href={chainHref(keyOf(group))}>Open all {group.files.length} and decide</a>, or
								tighten Alike above to split the chain into smaller groups.
							</p>
						{/if}

						<div class="files" style:--cards={Math.min(group.files.length, group.too_big ? 6 : 8)}>
							{#each group.files.slice(0, group.too_big ? 6 : 8) as file (file.id)}
								<div class="file" class:keeping={file.id === keep}>
									<Hint
										onlyWhy
										heading={nameOf(file)}
										sentence={file.concealed ? GREYED.fileHidden : ''}
										stretch
										shrinks
									>
										<Pressable
											class="preview"
											feedback="none"
											radius="sm"
											onclick={() => look(group, file)}
											disabled={file.concealed}
											aria-label="Open {nameOf(file)}"
										>
											<!--
										`Thumb`, which leaves the ground for a missing still.
										-->
											<Thumb
												kind="asset"
												id={file.id}
												art={file.art}
												concealed={file.concealed}
												fit="whole"
											/>
										</Pressable>
									</Hint>

									{#if file.concealed}
										<p class="unknown">Hidden. Unlock Hidden to see this file.</p>
									{:else}
										<p class="name"><FileName name={nameOf(file)} /></p>
										<!--
										Where it is, often the only thing telling copies apart.
										-->
										{#if file.where}
											<p class="where"><PathText path={file.where} /></p>
										{/if}
										<p class="facts data">
											{formatBytes(file.size_bytes)}{formatDimensions(file.width, file.height)
												? ` \u00b7 ${formatDimensions(file.width, file.height)}`
												: ''}{file.duration_ms ? ` \u00b7 ${formatDuration(file.duration_ms)}` : ''}
										</p>
									{/if}

									{#if group.too_big}
										<!-- Nothing to mark: see the caution above. -->
									{:else if file.id === keep}
										<p class="kept"><Icon name="check_circle" /> Keeping this one</p>
									{:else}
										<!--
										The override writes nothing: mark a different file and
										confirm the page.
										-->
										<div class="choose">
											<Hint
												onlyWhy
												heading="Keep this one instead"
												sentence={file.concealed ? GREYED.fileHidden : ''}
											>
												<Button
													tone="ghost"
													disabled={view.busy || file.concealed}
													aria-label="Keep {nameOf(file)} instead"
													onclick={() => view.choose(group, file.id)}
												>
													Keep this one instead
												</Button>
											</Hint>
										</div>
									{/if}
								</div>
							{/each}
							{#if group.files.length > (group.too_big ? 6 : 8)}
								<p class="more">
									{#if group.too_big}
										<a href={chainHref(keyOf(group))}>and {counted(group.files.length - 6)} more</a>
									{:else}
										and {counted(group.files.length - 8)} more
									{/if}
								</p>
							{/if}
						</div>

						{#if !group.too_big && !group.files.some((one) => one.concealed)}
							<!--
							Not on a chain or a group with a vaulted file: the server refuses both.
							-->
							<footer>
								<Button
									tone="ghost"
									disabled={momentary(view.busy)}
									onclick={() => void askToKeepAll(group)}
								>
									Keep all
								</Button>
								{#if keep !== null}
									<Button
										tone="ghost"
										icon="delete"
										disabled={momentary(view.busy)}
										aria-label="Delete other copies and keep {keptName(view.markedIn(group))}"
										onclick={() => askToDelete(group)}
									>
										Delete other copies
									</Button>
								{/if}
							</footer>
						{/if}
					</DecisionCard>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<ConfirmDialog
	bind:open={confirmOpen}
	title={deletingOne
		? 'Delete the other copies in this group?'
		: 'Delete the other copies on this page?'}
	{consequence}
	confirmLabel="Delete other copies"
	destructive
	extra={deletingOne ? undefined : countedFiles}
	onconfirm={doConfirm}
/>

{#snippet countedFiles()}
	<CountedFiles
		going={named(eachOnce(view.goingFrom(deleting)))}
		kept={named(keptIn(deleting))}
		onfollowed={() => (confirmOpen = false)}
	/>
{/snippet}

<ConfirmDialog
	bind:open={carryOpen}
	title="Copy details to the duplicates?"
	consequence={`${counted(view.carry.files)} ${view.carry.files === 1 ? 'file' : 'files'} in ${counted(view.carry.groups)} ${view.carry.groups === 1 ? 'group' : 'groups'} gain the person or Site already on a copy that looks the same. Nothing is deleted, and you can undo each file separately in History, under Decisions.`}
	confirmLabel="Copy details"
	onconfirm={doCarry}
/>

<ConfirmDialog
	bind:open={dismissOpen}
	title={dismissing && keeping.length === dismissing.files.length
		? `Keep all ${counted(dismissing.files.length)} files?`
		: 'Keep all files?'}
	consequence={keepAllSays}
	confirmLabel="Keep all"
	onconfirm={doDismiss}
/>

<style>
	/* The panel is what the closer look is positioned against, which is what keeps it inside. */
	section {
		position: relative;
	}

	.dials {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-4);
	}

	.dial {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.dial-label {
		font: var(--text-body);
		color: var(--sift-ink-2);
		white-space: nowrap;
	}

	.standing {
		margin: 0;
		flex: 1 1 20ch;
		min-inline-size: 0;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.presses {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.standing-facts {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-end: var(--space-4);
	}

	/* Machine facts line up in a column, so a stack of sizes can be read down rather than across. */
	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.groups {
		list-style: none;
		margin: 0 0 var(--space-4);
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.groups header {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
	}

	.chain-note {
		margin: 0;
		max-width: var(--reading-measure);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.chain-note a {
		color: var(--sift-accent-text);
	}

	.shape {
		color: var(--sift-ink-3);
		font: var(--text-micro);
	}

	/* Every card of a group in one row where it fits at 120px, each at most 160px: `1fr` tracks
	 * under a `--cards` ceiling, `auto-fit` so empty tracks collapse. */
	.files {
		display: grid;
		/* One card's width, named once: the grid's ceiling and the tile's own height read it. */
		--card: 160px;
		grid-template-columns: repeat(auto-fit, minmax(min(120px, 100%), 1fr));
		max-inline-size: calc(var(--cards) * var(--card) + (var(--cards) - 1) * var(--space-3));
		gap: var(--space-3);
	}

	/* The "and N more" line is the group's foot, not a ninth card. */
	.files > .more {
		grid-column: 1 / -1;
	}

	.file {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	/* The keeper is marked on the file, which is what somebody skims for. */
	.keeping {
		outline: 2px solid var(--sift-accent);
		outline-offset: var(--space-2);
		border-radius: var(--radius-sm);
	}

	/* The outline on the picture, reserved transparent so it steps in; global, as Pressable's. */
	.file :global(.preview img) {
		outline: 2px solid transparent;
		outline-offset: 2px;
		transition: outline-color var(--dur-instant) var(--ease);
	}

	.file :global(.preview:hover:not(:disabled) img) {
		outline: 2px solid var(--sift-line-strong);
		outline-offset: 2px;
	}

	/* Square and uncropped, as nothing may be hidden when choosing a copy to delete. */
	.file :global(img.whole) {
		max-block-size: var(--card);
	}

	.name,
	.where,
	.facts,
	.unknown,
	.kept,
	.more {
		margin: 0;
		overflow-wrap: anywhere;
	}

	.name {
		font: var(--text-body-sm);
		color: var(--sift-ink);
	}

	.where {
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	.facts {
		font: var(--text-micro);
		color: var(--sift-ink-2);
	}

	.unknown,
	.more {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* Words beside the tick, at a control's height. */
	.kept {
		display: flex;
		align-items: center;
		min-block-size: var(--control-height);
		gap: var(--space-1);
		font: var(--text-label);
		color: var(--sift-accent-text);
	}

	.groups footer {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: var(--space-2);
	}

	/* The presses of a group on one line at the tiles' foot. */
	.choose {
		display: flex;
	}

	.choose,
	.kept {
		margin-block-start: auto;
	}

	/* The tile's width inside its Hint. */
	.file :global(.preview) {
		inline-size: 100%;
	}
</style>
