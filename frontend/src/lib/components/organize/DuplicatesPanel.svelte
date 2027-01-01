<script lang="ts">
	import { counted, filesSaid, withCopies } from '$lib/entity/entity-counts';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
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

	const DUPLICATES_TASK = 'duplicates';
	const COMPARED: RunWords = {
		ran: (when) => `Last checked for duplicates ${when}.`,
		failed: (when) => `The last check for duplicates failed ${when}.`,
		canceled: (when) => `The last check for duplicates was canceled ${when}.`
	};

	const KEEP_SETTING = 'dedup.keep';
	const LEVEL_SETTING = 'dedup.level';
	const GAP_SETTING = 'dedup.max_duration_gap_seconds';

	let problem = $state<string | undefined>(undefined);
	const stayed = new NotDeleted();

	const PAGE = 24;

	const paging = new CardPaging(PAGE);
	const path = address.url.pathname;
	let arriving = true;

	const NARROW = 'show';
	const NEEDS_YOU = 'needs-you';
	const needsYou = $derived(address.url.searchParams.get(NARROW) === NEEDS_YOU);
	let confirmOpen = $state(false);
	let deleting = $state.raw<Marked[]>([]);
	let deletingOne = $state(false);
	let dismissing = $state<Group | null>(null);
	let dismissOpen = $state(false);
	let dismissGone = $state.raw<string[] | null>([]);
	let carryOpen = $state(false);

	let panel = $state<HTMLElement | null>(null);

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
		if (typeof box.scrollTo === 'function') box.scrollTo({ top: 0 });
	});

	async function load(): Promise<void> {
		if (!(await view.fillGroups(paging, needsYou))) return;
		const first = view.groups[0];
		rememberAnchor(address.url, path, first ? keyOf(first) : null, paging.offset);
	}

	let narrowedAt: boolean | null = null;
	$effect(() => {
		void paging.offset;
		void paging.size;
		const narrowed = needsYou;
		if (arriving) {
			arriving = false;
			narrowedAt = narrowed;
			paging.arrive(untrack(() => anchorIn(address.url)));
		} else if (narrowed !== narrowedAt) {
			narrowedAt = narrowed;
			if (untrack(() => paging.restart())) return;
		}
		untrack(() => void load());
	});

	whenChanged(libraryChanges, () => void load());
	whenChanged(settingChanges, () => void load());

	$effect(() => {
		void libraryChanges.generation;
		void settingChanges.generation;
		untrack(() => void view.loadCarry());
	});

	async function reread(fromTheFront: boolean): Promise<void> {
		if (fromTheFront && paging.restart()) return;
		await load();
	}

	function narrowTo(on: boolean): void {
		void goto(on ? `${path}?${NARROW}=${NEEDS_YOU}` : path, { reset: false });
	}

	let revealed = '';

	$effect(() => {
		const wanted = address.url.hash.slice(1);
		if (!wanted || wanted === revealed || view.groups.length === 0) return;
		if (revealAnchored(wanted)) revealed = wanted;
	});

	function look(group: Group, file: GroupFile) {
		openAsset(
			file.id,
			group.files.map((one) => ({ id: one.id, runs: one.media_type !== 'image' }))
		);
	}

	function nameOf(file: GroupFile): string {
		return file.original_filename || `the file with the ID ending ${file.id.slice(-6)}`;
	}

	const copiesIn = (files: GroupFile[]) =>
		files.reduce((total, one) => total + (one.copies ?? 1), 0);

	const freedBy = (files: GroupFile[]) =>
		files.reduce((total, one) => total + (one.size_bytes ?? 0) * (one.copies ?? 1), 0);

	function shapeOf(group: Group): string {
		const files = `${counted(group.files.length)} files`;
		if (group.too_big) return `${files} chained together`;
		const keep = view.keeperOf(group);
		if (keep === null) return `${files}, and Sift couldn't choose between them`;
		const going = group.files.filter((one) => one.id !== keep);
		const copies = copiesIn(going);
		const gone = copies > going.length ? `${counted(copies)} copies` : counted(going.length);
		return `${files}, ${gone} would be deleted, frees ${formatBytes(freedBy(going))}`;
	}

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

	const linked = (files: GroupFile[]) => filesNamed(named(files));

	function askToDelete(group: Group | null) {
		deletingOne = group !== null;
		deleting = group ? [view.markedIn(group)] : view.marked;
		confirmOpen = true;
	}

	function keptName({ group, keep }: Marked): string {
		const kept = group.files.find((one) => one.id === keep);
		return kept ? nameOf(kept) : '';
	}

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
		await reread(false);
		answered.changed();
	}

	async function askToKeepAll(group: Group) {
		const gone = await view.missingFrom(group);
		if (left) return;
		[dismissing, dismissGone] = [group, gone];
		dismissOpen = true;
	}

	const keeping = $derived(
		(dismissing?.files ?? []).filter((one) => dismissGone !== null && !dismissGone.includes(one.id))
	);

	const keepAllSays = $derived.by(() => {
		if (!dismissing) return '';
		const { files } = dismissing;
		const never = 'suggest them as duplicates again.';
		if (dismissGone === null)
			return `Sift won't suggest these ${filesSaid(files.length)} as duplicates again.`;
		const gone = files.filter((one) => !keeping.includes(one));
		if (gone.length === 0)
			return `Sift keeps all ${counted(files.length)} files and won't ${never}`;
		const missing =
			gone.length === 1
				? `${nameOf(gone[0])} isn't on your disk.`
				: `${counted(gone.length)} files aren't on your disk.`;
		if (keeping.length === 0) return `${missing} Sift won't ${never}`;
		const kept =
			keeping.length === 1
				? `Sift keeps the other file, ${nameOf(keeping[0])},`
				: `Sift keeps the other ${filesSaid(keeping.length)}`;
		return `${missing} ${kept} and won't ${never}`;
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
					if (left || needsYou !== narrowed) return;
					const before = was - paging.offset;
					if (alone && before > 0 && before <= paging.size) paging.goTo(was, was + 1);
					else await load();
				}
			});
		} else answered.changed();
		await reread(false);
	}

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

	function missingMessage(missing: GroupFile[]): string | undefined {
		if (missing.length === 0) return undefined;
		return missing.length === 1
			? `${nameOf(missing[0])} isn't on your disk, so Sift didn't delete anything in its group. If you moved it, scan its new folder in Browse, or choose Keep all to remove the group from this list.`
			: `${counted(missing.length)} files you want to keep aren't on your disk, so Sift didn't delete anything in their groups. If you moved them, scan their new folders in Browse, or choose Keep all to remove each group from this list.`;
	}

	function movedMessage(unknown: number): string | undefined {
		if (unknown === 0) return undefined;
		return unknown === 1
			? 'Sift skipped 1 group because it changed.'
			: `Sift skipped ${counted(unknown)} groups because they changed.`;
	}

	const hidden = $derived(Math.max(0, view.summary.pendingTotal - view.summary.matching));

	const chooser = $derived(view.summary.rules.map((one) => ({ value: one.key, label: one.label })));

	const closeness = $derived(
		view.summary.levels.map((one) => ({ value: one.key, label: one.label }))
	);

	const keepUnread = $derived(chooser.length === 0);
	const alikeUnread = $derived(closeness.length === 0);

	const standing = $derived.by(() => {
		if (!view.loaded) return '';
		const groups = `${counted(view.summary.total)} ${view.summary.total === 1 ? 'group' : 'groups'}`;
		const needs =
			view.summary.needsYou > 0
				? ` ${counted(view.summary.needsYou)} ${view.summary.needsYou === 1 ? 'needs' : 'need'} your input.`
				: '';
		const carry =
			view.carry.files > 0
				? ` ${counted(view.carry.files)} ${view.carry.files === 1 ? 'file' : 'files'} can copy details from a duplicate.`
				: '';
		if (view.summary.total === 0) return `${needs}${carry}`.trim();
		return `${groups}. Sift chose which copy to keep in ${counted(view.summary.total - view.summary.needsYou)} of them.${needs}${carry}`;
	});

	const consequence = $derived.by(() => {
		const going = view.goingFrom(deleting);
		if (going.length === 0) return '';
		const bytes = freedBy(going);
		const copies = copiesIn(going);
		if (deletingOne) {
			const files = going.length === 1 ? nameOf(going[0]) : `the other ${filesSaid(going.length)}`;
			const gone = withCopies(files, going.length, copies);
			return `Sift keeps ${keptName(deleting[0])} and permanently deletes ${gone} from your disk. This frees up ${formatBytes(bytes)}.`;
		}
		const others = `the other ${counted(going.length)}`;
		const gone = withCopies(
			copies > going.length ? `the other ${filesSaid(going.length)}` : others,
			going.length,
			copies
		);
		return (
			`For ${counted(deleting.length)} ${deleting.length === 1 ? 'group' : 'groups'}, Sift keeps ` +
			`the marked file and permanently deletes ${gone} from your disk. ` +
			`This frees up ${formatBytes(bytes)}.`
		);
	});
</script>

<section bind:this={panel}>
	<Problem
		failure={problem === undefined ? view.failure : null}
		message={problem ?? view.rereadProblem}
	/>
	<NotDeletedList files={stayed.files} noun="files" why="The folder may be read-only." />

	<PanelBar>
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
				{#if !view.loaded}<DialUnread />{:else}<NumberInput
						value={Math.round((view.summary.maxDurationGapMs ?? 0) / 1000)}
						min={0}
						max={view.summary.maxDurationGapLimit}
						unit="sec"
						automatic={view.summary.maxDurationGapWord ?? undefined}
						label="Maximum difference in length"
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
				<Button disabled={momentary(view.busy)} onclick={() => narrowTo(!needsYou)}>
					{needsYou ? 'Show all groups' : 'Show groups that need your input'}
				</Button>
			{/if}
			{#if view.carry.files > 0}
				<Button
					icon="content_copy"
					disabled={momentary(view.busy)}
					onclick={() => (carryOpen = true)}
				>
					Copy details
				</Button>
			{/if}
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

	<div class="standing-facts">
		{#if view.summary.awaitingFingerprint > 0}
			<Note>
				{#if view.summary.awaitingOne}
					<AssetLink id={view.summary.awaitingOne.id}>{view.summary.awaitingOne.name}</AssetLink>
					doesn't have a fingerprint yet, so it isn't
				{:else}
					<strong class="data">{counted(view.summary.awaitingFingerprint)}</strong>
					{view.summary.awaitingFingerprint === 1
						? "video doesn't have a fingerprint yet, so it isn't"
						: "videos don't have fingerprints yet, so they aren't"}
				{/if}
				in this list. Sift does this in the background, and you can follow the task in Activity.
			</Note>
		{/if}

		{#if view.summary.cannotFingerprint > 0}
			<Note tone="caution">
				{#if view.uncompared}
					<AssetLink id={view.uncompared.id}>{view.uncompared.name}</AssetLink>
					can't
				{:else if view.summary.cannotFingerprint > 1}
					<a href={leftOutWall(UNCOMPARED)}>
						<strong class="data">{counted(view.summary.cannotFingerprint)}</strong> files
					</a>
					can't
				{:else}
					<strong class="data">1</strong> file can't
				{/if}
				be compared. Sift couldn't read
				{view.summary.cannotFingerprint === 1 ? 'its frames' : 'their frames'}.
			</Note>
		{/if}
		{#if hidden > 0}
			<Note>
				<strong class="data">{counted(hidden)}</strong>
				more {hidden === 1 ? 'group appears' : 'groups appear'} with a looser setting. To see {hidden ===
				1
					? 'it'
					: 'them'}, change How similar duplicates must be.
			</Note>
		{/if}
		{#if view.summary.concealed > 0}
			<Note>
				<strong class="data">{counted(view.summary.concealed)}</strong>
				{view.summary.concealed === 1 ? 'group is' : 'groups are'} hidden and not shown here. Unlock Hidden
				to review {view.summary.concealed === 1 ? 'it' : 'them'}.
			</Note>
		{/if}
	</div>

	{#if view.loading && view.groups.length === 0}
		<PanelLoading of="groups" />
	{:else if !view.loaded}
		<Problem
			failure={view.failure}
			message="Sift couldn't load duplicates. Reload the page to try again."
		/>
	{:else if view.groups.length === 0}
		<Empty scope="block">
			{#if needsYou}
				Nothing on this page needs your input. Sift chose which copy to keep in every group.
			{:else if view.summary.pendingTotal === 0}
				No duplicates to review.
			{:else}
				No duplicates with your current settings. Choose a looser setting for How similar duplicates
				must be to see more.
			{/if}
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
			{#each view.groups as group (keyOf(group))}
				{@const keep = view.keeperOf(group)}
				<li id="group-{keyOf(group)}">
					<DecisionCard unsettled={group.too_big}>
						<header>
							<Chip>{describeCloseness(group)}</Chip>
							<span class="shape data">{shapeOf(group)}</span>
						</header>

						{#if group.too_big}
							<p class="chain-note">
								Each file in this chain is similar to the next one, but the first and last may look
								completely different.
								<a href={chainHref(keyOf(group))}>Open all {group.files.length} and decide</a>, or
								choose a stricter setting to split it into smaller groups.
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

									{:else if file.id === keep}
										<p class="kept"><Icon name="check_circle" /> Keeping this one</p>
									{:else}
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
	consequence={`${counted(view.carry.files)} ${view.carry.files === 1 ? 'file' : 'files'} in ${counted(view.carry.groups)} ${view.carry.groups === 1 ? 'group' : 'groups'} get the Person or Site from a copy that looks the same. This doesn't delete anything, and you can undo it for each file in History, under Decisions.`}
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

	.files {
		display: grid;
		--card: 160px;
		grid-template-columns: repeat(auto-fit, minmax(min(120px, 100%), 1fr));
		max-inline-size: calc(var(--cards) * var(--card) + (var(--cards) - 1) * var(--space-3));
		gap: var(--space-3);
	}

	.files > .more {
		grid-column: 1 / -1;
	}

	.file {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.keeping {
		outline: 2px solid var(--sift-accent);
		outline-offset: var(--space-2);
		border-radius: var(--radius-sm);
	}

	.file :global(.preview img) {
		outline: 2px solid transparent;
		outline-offset: 2px;
		transition: outline-color var(--dur-instant) var(--ease);
	}

	.file :global(.preview:hover:not(:disabled) img) {
		outline: 2px solid var(--sift-line-strong);
		outline-offset: 2px;
	}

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

	.choose {
		display: flex;
	}

	.choose,
	.kept {
		margin-block-start: auto;
	}

	.file :global(.preview) {
		inline-size: 100%;
	}
</style>
