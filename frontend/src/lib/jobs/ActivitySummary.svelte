<script lang="ts">
	/* The passes and housekeeping above the queue: one row each, with Run now, pause and cancel. */
	import {
		Badge,
		Button,
		DataRow,
		ContextMenuGroup,
		ContextMenuItem,
		DataRows,
		MenuButton,
		ProgressBar,
		SettingLink
	} from '$lib/components/common';
	import Icon from '$lib/components/Icon.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import HintPress from '$lib/tips/HintPress.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import TasksLeftOut from '$lib/settings-ui/TasksLeftOut.svelte';
	import ListedOnes, { type ListedPage } from '$lib/settings-ui/ListedOnes.svelte';
	import { hrefOfPiece } from '$lib/components/common/history';
	import { pieceOf, thing } from '$lib/components/common/toast-pieces';
	import {
		ACTIVITY_ACTIONS,
		ACTIVITY_CARD,
		ACTIVITY_COLUMNS,
		nowState,
		SUB_TASK_OFF,
		type ChoreView,
		type Pass,
		type PassPart
	} from './family';
	import { LABELS } from '$lib/components/common/Badge.svelte';
	import { COPY } from './JobsScreen.search';
	import type { Queue, Which } from './queue.svelte';
	import { pressTasks } from './tasks.svelte';
	import { leftOut } from './left-out.svelte';

	interface Props {
		queue: Queue;
		queues: Pass[];
		chored: ChoreView[];
		compact: boolean;
		onshowfailed: () => void;
		onpause: (which: Which, paused: boolean, title: string) => Promise<void>;
		oncancelpass: (which: Which, title: string) => void;
	}

	let {
		queue,
		queues,
		chored,
		compact,
		onshowfailed: showFailed,
		onpause: doPause,
		oncancelpass: askCancelPass
	}: Props = $props();

	/* What a state's Hint says. A held task's status is its own reason, except a bare Blocked. */
	function hintOf(one: Pass | ChoreView): keyof typeof COPY.stateHint {
		if (one.now === SUB_TASK_OFF) return 'off';
		return one.tone === 'warn' && one.now !== LABELS.blocked ? 'held' : one.tone;
	}

	/* The way to a library folder a pass waits for, or null before its first scan. */
	function wayTo(folder: Pass['waitingFor'][number]): string | null {
		return folder.id ? hrefOfPiece(pieceOf(thing('folder', folder.id, folder.name))) : null;
	}

	function foldersPage(folders: Pass['waitingFor'], limit: number, offset: number): ListedPage {
		const items = folders.map((one) => ({
			key: one.id ?? one.name,
			id: one.id ?? null,
			name: one.name
		}));
		return { total: items.length, items: items.slice(offset, offset + limit) };
	}

	/* The one list above the queue: a group heading, the group's rows, and under a pass of
	   several kinds one row per kind. */
	type Line =
		| { kind: 'group'; id: string; title: string }
		| { kind: 'heads'; id: string }
		| { kind: 'pass'; id: string; pass: Pass }
		| { kind: 'part'; id: string; pass: Pass; part: PassPart }
		| { kind: 'chore'; id: string; chore: ChoreView };

	/* A pass of several kinds folds its rows under an arrow and starts folded; a phone's card
	   list has no arrow track, so there the kinds are always shown. */
	let openPasses = $state<string[]>([]);
	function togglePass(id: string): void {
		openPasses = openPasses.includes(id)
			? openPasses.filter((one) => one !== id)
			: [...openPasses, id];
	}

	/* Library tasks' heading stands over the list, so the columns' heading row the list draws is
	   under it; Other tasks says its own columns, which end on the last run, under its heading. */
	const lines = $derived<Line[]>([
		...queues.flatMap((pass): Line[] => [
			{ kind: 'pass', id: `pass:${pass.id}`, pass },
			...(phoneWidth.yes || openPasses.includes(pass.id) ? pass.parts : []).map((part): Line => ({
				kind: 'part',
				id: `part:${pass.id}:${part.type}`,
				pass,
				part
			}))
		]),
		{ kind: 'group', id: 'group:housekeeping', title: COPY.groups.housekeeping },
		...(phoneWidth.yes ? [] : [{ kind: 'heads', id: 'heads:housekeeping' } as Line]),
		...chored.map((chore): Line => ({ kind: 'chore', id: `chore:${chore.id}`, chore }))
	]);

	/* Run now here is the task's own Run now (`pressTasks`), one press with one sentence; a pass
	   presses what the server says it is (`runs`), less a sub-task switched off. */
	function pressesOf(one: Pass | ChoreView): { task: string; parts?: string[] }[] {
		if ('runs' in one && one.runs.length > 0)
			return one.runs.map((run) => ({ task: run.task, parts: run.parts ?? undefined }));
		return one.task ? [{ task: one.task }] : [];
	}

	/* A card's facts stand under its state's own chip, so words the chip already says are not said. */
	const apart = (said: string, now: string): string =>
		phoneWidth.yes && said.replace(/\.$/, '') === now ? '' : said;

	/* A card has no column's heading over the words to say whose time it is. */
	const lastSaid = (chore: ChoreView): string =>
		phoneWidth.yes ? `${COPY.columns.last}: ${chore.last}` : chore.last;

	/* A pass's time, with its sentence after it on a card; in columns the sentence is under the row. */
	function timeSaid(pass: Pass): string {
		if (!phoneWidth.yes) return pass.when;
		return [apart(pass.when, pass.now).replace(/\.$/, ''), pass.aside].filter(Boolean).join('. ');
	}

	function underSaid(pass: Pass): string {
		return [phoneWidth.yes ? null : pass.aside, pass.pace].filter(Boolean).join(' ');
	}

	async function runNow(one: Pass | ChoreView): Promise<void> {
		await pressTasks(pressesOf(one), 'now');
		void queue.refresh();
	}
</script>

<!-- A pass's or a sub-task's pause (or resume) and cancel: glyph presses, named on the hover. -->
{#snippet holdAndCancel(which: Which, title: string, paused: boolean)}
	<Tooltip label={paused ? COPY.resume : COPY.pause}>
		<Button
			tone="ghost"
			onclick={() => void doPause(which, !paused, title)}
			aria-label="{paused ? COPY.resume : COPY.pause}: {title}"
		>
			<Icon name={paused ? 'play_arrow' : 'pause'} size={16} />
		</Button>
	</Tooltip>
	<Tooltip label={COPY.cancel}>
		<Button
			tone="ghost"
			onclick={() => askCancelPass(which, title)}
			aria-label="{COPY.cancel}: {title}"
		>
			<Icon name="close" size={16} />
		</Button>
	</Tooltip>
{/snippet}

<!-- A card's presses on a phone, as the rows of the one sheet behind its three dots. -->
{#snippet cardPresses(title: string, run: (() => void) | null, which?: Which, paused = false)}
	{#if run || which}
		<MenuButton label="More for {title}">
			<ContextMenuGroup>
				{#if run}<ContextMenuItem label={COPY.runNow} icon="play_arrow" onselect={run} />{/if}
				{#if which}
					<ContextMenuItem
						label={paused ? COPY.resume : COPY.pause}
						icon={paused ? 'play_arrow' : 'pause'}
						onselect={() => void doPause(which, !paused, title)}
					/>
					<ContextMenuItem
						label={COPY.cancel}
						icon="close"
						onselect={() => askCancelPass(which, title)}
					/>
				{/if}
			</ContextMenuGroup>
		</MenuButton>
	{/if}
{/snippet}

<!-- One list for passes and housekeeping on the tab's columns (`ACTIVITY_COLUMNS`), so every
     status stands at one x; every row is listed, work or not, so none jumps as queues fill. -->
<!-- On a phone the same list as cards (`ACTIVITY_CARD`): a list reads its columns once, when
     it is made, so it is made again when the window crosses the phone's width. -->
{#key phoneWidth.yes}
	<SectionHeading>{COPY.groups.passes}</SectionHeading>
	<DataRows
		items={lines}
		key={(line: Line) => line.id}
		label={COPY.summaryLabel}
		columns={phoneWidth.yes ? ACTIVITY_CARD : ACTIVITY_COLUMNS}
		actions={phoneWidth.yes ? undefined : ACTIVITY_ACTIONS}
		folds={!phoneWidth.yes}
		standing={!phoneWidth.yes}
		edges
		ruledHeads
	>
		{#snippet row(line: Line)}
			{#if line.kind === 'group'}
				<DataRow><SectionHeading>{line.title}</SectionHeading></DataRow>
			{:else if line.kind === 'heads'}
				<DataRow
					cells={{ name: headTask, bar: headLast, left: headLeft, status: headStatus }}
					spans={{ bar: 'count' }}
					{compact}
				/>
				{#snippet headTask()}<span class="col-head">{COPY.columns.task}</span>{/snippet}
				{#snippet headLast()}<span class="col-head">{COPY.columns.last}</span>{/snippet}
				{#snippet headLeft()}<span class="col-head">{COPY.columns.left}</span>{/snippet}
				{#snippet headStatus()}<span class="col-head">{COPY.columns.status}</span>{/snippet}
			{:else if line.kind === 'part'}
				<!-- One kind of a pass that is several: under the pass, its own bar and count. -->
				<DataRow
					indent={1}
					cells={phoneWidth.yes
						? { card: partCard }
						: { name: partName, bar: partBar, count: partCount }}
					actions={phoneWidth.yes ? undefined : partActions}
					{compact}
				/>
				{#snippet partCard()}
					<span class="card">
						<span class="card-head">
							{@render partName()}
							{@render cardPresses(
								line.part.label,
								null,
								{ type: line.part.type },
								line.part.paused
							)}
						</span>
						<span class="card-facts">{@render partCount()}</span>
						{@render partBar()}
					</span>
				{/snippet}
				<!-- A sub-task's own pause and cancel, as its pass has them. -->
				{#snippet partActions()}
					<span class="row-actions">
						{@render holdAndCancel({ type: line.part.type }, line.part.label, line.part.paused)}
					</span>
				{/snippet}
				{#snippet partName()}<span class="pass-title">{line.part.label}</span>{/snippet}
				{#snippet partBar()}<ProgressBar
						value={line.part.progress}
						label={`${line.part.label}: ${line.part.count}`}
					/>{/snippet}
				{#snippet partCount()}<span class="pass-count" data-live>{line.part.count}</span>{/snippet}
			{:else}
				{@const one = line.kind === 'pass' ? line.pass : line.chore}
				<DataRow
					cells={phoneWidth.yes
						? { card: lineCard }
						: line.kind === 'pass'
							? {
									name: title,
									status: nowWord,
									left: timeLeft,
									bar: passBar,
									count: passCount
								}
							: { name: title, status: nowWord, left: timeLeft, bar: lastRun }}
					spans={line.kind === 'chore' && !phoneWidth.yes ? { bar: 'count' } : undefined}
					actions={phoneWidth.yes ? undefined : lineActions}
					expanded={line.kind === 'pass' && line.pass.parts.length > 0 && !phoneWidth.yes
						? openPasses.includes(line.pass.id)
						: undefined}
					ontoggle={line.kind === 'pass' && line.pass.parts.length > 0 && !phoneWidth.yes
						? () => togglePass(line.pass.id)
						: undefined}
					toggleLabel="the parts of {one.title}"
					expansion={line.kind === 'pass' && underSaid(line.pass) && !phoneWidth.yes
						? paceLine
						: undefined}
					{compact}
				/>
				<!-- The row's sentences, on a line of its own under the cells: none is squeezed into
				     the Time left column. -->
				{#snippet paceLine()}
					{#if line.kind === 'pass'}<span class="pass-pace" data-live="sometimes">
							{underSaid(line.pass)}
						</span>{/if}
				{/snippet}
				<!-- Run now, the task's own press; on a pass its pause and cancel after it. -->
				{#snippet lineActions()}
					<span class="row-actions">
						{#if pressesOf(one).length > 0}
							<Button tone="link" onclick={() => void runNow(one)}>
								{COPY.runNow}
							</Button>
						{/if}
						{#if line.kind === 'pass'}
							{@render holdAndCancel(
								{ family: line.pass.id as Which['family'] },
								one.title,
								line.pass.paused
							)}
						{/if}
					</span>
				{/snippet}
				<!--
					The row as a card: the same cells, one under another, in the order they read
					across.
				-->
				{#snippet lineCard()}
					<span class="card">
						<span class="card-head">
							{@render title()}
							{@render cardPresses(
								one.title,
								pressesOf(one).length > 0 ? () => void runNow(one) : null,
								line.kind === 'pass' ? { family: line.pass.id as Which['family'] } : undefined,
								line.kind === 'pass' && line.pass.paused
							)}
						</span>
						{#if line.kind === 'pass'}{@render passBar()}{/if}
						<span class="card-facts">
							{#if line.kind === 'pass'}{@render passCount()}{:else}{@render lastRun()}{/if}{@render timeLeft()}{@render nowWord()}
						</span>
						{#if line.kind === 'pass' && line.pass.pace}{@render paceLine()}{/if}
					</span>
				{/snippet}
				{#snippet title()}
					{#if line.kind === 'pass' && line.pass.id in COPY.taskHint}
						<!-- A name is not a control, so the press at its end carries the Hint. -->
						<span class="pass-named">
							<span class="pass-title">{one.title}</span>
							<HintPress
								heading={one.title}
								sentence={COPY.taskHint[line.pass.id as keyof typeof COPY.taskHint]}
								label="About {one.title}"
							/>
						</span>
					{:else}<span class="pass-title">{one.title}</span>{/if}
				{/snippet}
				<!-- The state as a pill, the shape Done and Failed wear on the rows under it: up to
			     date is done's, waiting on something is blocked's, work under way is the In
			     progress chip the job rows under it wear (blue, its mark turning), anything else
			     is quiet. -->
				<!-- On the app's tooltip as well, as a column can cut the pill's words short; a failed
			     pass's hover says why, and pressed it opens the failed ones below. -->
				{#snippet nowWord()}
					<span class="now-cell" data-live>
						{#if line.kind === 'pass' && line.pass.why}
							<Hint heading={one.now} sentence={COPY.failedWhy(line.pass.why)} shrinks>
								<Button tone="quiet" onclick={showFailed}>
									<Badge state={nowState(one.tone)} label={one.now} />
								</Button>
							</Hint>
						{:else if line.kind === 'pass' && line.pass.waitingFor.length > 0}
							{@const folders = line.pass.waitingFor}
							{@const way = folders.length === 1 ? wayTo(folders[0]) : null}
							<Hint heading={one.now} sentence={COPY.stateHint.held} shrinks>
								{#if way}
									<a class="waiting-for" href={way}>
										<Badge state={nowState(one.tone)} label={one.now} />
									</a>
								{:else if folders.length === 1}
									<Badge state={nowState(one.tone)} label={one.now} />
								{:else}
									<ListedOnes
										title={COPY.waitingFolders}
										door={COPY.waitingFoldersDoor}
										kind="folder"
										load={async (limit, offset) => foldersPage(folders, limit, offset)}
										tone="quiet"
									>
										<Badge state={nowState(one.tone)} label={one.now} />
									</ListedOnes>
								{/if}
							</Hint>
						{:else}
							<Hint heading={one.now} sentence={COPY.stateHint[hintOf(one)]} shrinks>
								<Badge state={nowState(one.tone)} label={one.now} />
							</Hint>
						{/if}
						<!-- The files its products gave up on, beside the state and never in its place:
						     a Failed chip that says why on the hover and opens those files. -->
						{#if line.kind === 'pass' && line.pass.leftOut > 0}
							<Hint
								heading={COPY.failedFiles(line.pass.leftOut)}
								sentence={COPY.failedFilesWhy(line.pass.leftOut)}
								shrinks
							>
								<TasksLeftOut
									products={leftOut.named(line.pass.leftOutOf)}
									title={one.title}
									tone="quiet"
								>
									<Badge state="failed" label={COPY.failedFiles(line.pass.leftOut)} />
								</TasksLeftOut>
							</Hint>
						{/if}
					</span>
				{/snippet}
				<!-- An estimate, or the reason there is not going to be one: "it cannot start" is an
			     answer to "when will it be done". A switched-off pass links to where it is
			     switched on. -->
				{#snippet timeLeft()}
					{#if line.kind === 'pass' && line.pass.settingLink}
						<span class="pass-eta" data-live>
							<SettingLink section="importing">{one.when}</SettingLink>
						</span>
					{:else}
						<span class="pass-eta" data-live>
							{line.kind === 'pass' ? timeSaid(line.pass) : one.when}
						</span>
					{/if}
				{/snippet}
				<!-- DONE OVER WHAT WANTS DOING, both counted from the library, so the bar is defined
			     while nothing runs. A pass of several kinds draws its bars on the rows under it. -->
				{#snippet passBar()}
					{#if line.kind === 'pass' && (line.pass.parts.length === 0 || line.pass.moving)}
						<ProgressBar value={line.pass.progress} label={`${one.title}: ${line.pass.done}`} />
					{/if}
				{/snippet}
				{#snippet passCount()}
					{#if line.kind === 'pass' && (line.pass.parts.length === 0 || line.pass.moving)}
						<span class="pass-count" data-live>{apart(line.pass.done, one.now)}</span>
					{/if}
				{/snippet}
				<!-- No bar for a chore: nothing counts the files that want a duplicate sweep, so the
			     bar and count columns say how the last run went instead. -->
				<!-- A run that failed says why on the hover, and the phrase opens the failed ones in
			     the list below, where its row carries the whole of what went wrong. -->
				{#snippet lastRun()}
					{#if line.kind === 'chore' && line.chore.why}
						<span class="pass-last" data-live>
							<Hint heading={COPY.failed} sentence={COPY.failedWhy(line.chore.why)}>
								<Button tone="link" class="failed-run" onclick={showFailed}>
									{lastSaid(line.chore)}
								</Button>
							</Hint>
						</span>
					{:else if line.kind === 'chore'}<span class="pass-last" data-live>
							{lastSaid(line.chore)}
						</span>{/if}
				{/snippet}
			{/if}
		{/snippet}
	</DataRows>
{/key}

<style>
	/* A row as a card on a phone: the cells one under another; the facts line wraps, not cuts. */
	.card {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		padding-block: var(--space-1);
	}

	.card-facts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		column-gap: var(--space-3);
		row-gap: var(--space-1);
	}

	/* The name at the start and the row's one action at the card's end, on one line. */
	.card-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
	}

	.card-facts > :empty {
		display: none;
	}

	.pass-title {
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.pass-named {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	/* How the last run went, where a pass draws its bar and count. */
	.pass-last {
		display: block;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	/* A failed run's phrase in the failure's ink, dotted under: there is more behind it. */
	.pass-last :global(.failed-run) {
		font: inherit;
		color: var(--sift-bad-text);
		text-decoration: underline dotted;
		text-underline-offset: 0.15em;
	}

	/* The row's own line under its cells: what sets its pace, quiet, and clear of the next row,
	   from the Progress column to the row's end rather than under the name. */
	.pass-pace {
		display: block;
		grid-column: 2 / -1;
		padding-block-end: var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	/* Words, so left: right-aligned sentences of different lengths have a ragged left edge. */
	/* The state's chip, and beside it the quieter one for what was left out. */
	.waiting-for {
		min-inline-size: 0;
		color: inherit;
		text-decoration: none;
	}

	.now-cell {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		row-gap: var(--space-1);
		min-inline-size: 0;
	}

	/* The state gives way, cut with an ellipsis and whole on its hover; the left-out chip never
	   does, and goes under the state where both do not fit, never into the next column. */
	.now-cell > :global(.wrap) {
		max-inline-size: 100%;
	}

	.now-cell > :global(.btn) {
		flex: none;
	}

	.pass-eta {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	/* Where a switched-off pass is switched back on: one line, as the state beside it. */
	.pass-eta :global(a) {
		white-space: nowrap;
	}

	/* A column's heading inside the list, as the list's own heading row draws one. */
	.col-head {
		display: block;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	/* The count beside its bar. */
	.pass-count {
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	/* A row's presses together at its end: Run now, then the glyphs. */
	.row-actions {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
	}
</style>
