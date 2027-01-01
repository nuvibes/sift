<script lang="ts" module>
	type Place = { offset: number; at: number };

	const places = new Map<string, Place>();
</script>

<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { onMount, tick, untrack } from 'svelte';
	import { beforeNavigate } from '$app/navigation';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { pressFiles, undoAt } from '$lib/api/history';
	import { api } from '$lib/api/client';
	import { copyText } from '$lib/shell/clipboard';
	import type { components } from '$lib/api/schema';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { vault } from '$lib/shell/vault.svelte';
	import {
		ANY,
		PAGE,
		kindChoices,
		readLedger,
		undoAll,
		verbChoices,
		type LedgerEvent
	} from '$lib/library/ledger';
	import { exactly, onRecord } from '$lib/shell/when';
	import type { Column } from '$lib/components/common/DataRows.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { SvelteMap, SvelteSet } from 'svelte/reactivity';
	import SwapReceipt from '$lib/components/swap/SwapReceipt.svelte';
	import UnlockButton from '$lib/components/vault/UnlockButton.svelte';
	import { scrollParent } from '$lib/grid/cards.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { COPY } from './Ledger.search';
	import { momentary } from '$lib/tips/greyed';

	const HISTORY_COLUMNS: readonly Column[] = [
		{ id: 'what', width: 'minmax(0, 1fr)' },
		{ id: 'act', width: '9rem', align: 'end' },
		{ id: 'at', width: '11rem', align: 'end' }
	];

	const HISTORY_CARD: readonly Column[] = [{ id: 'what', width: 'minmax(0, 1fr)' }];

	let events = $state<LedgerEvent[]>([]);
	let total = $state(0);
	let failed = $state<string | null>(null);
	let reading = $state(false);
	let asked = $state(false);

	interface Props {
		verb?: string;
		decisions?: boolean;
	}

	let { verb: startingVerb = ANY, decisions: startingDecisions = false }: Props = $props();

	let kind = $state(ANY);
	let verb = $state(untrack(() => startingVerb));
	const EVERYTHING = 'everything';
	const DECISIONS = 'decisions';
	let showing = $state(untrack(() => (startingDecisions ? DECISIONS : EVERYTHING)));
	const SHOW_CHOICES = [
		{ value: EVERYTHING, label: COPY.show.everything },
		{ value: DECISIONS, label: COPY.show.decisions }
	];

	const KIND_CHOICES = kindChoices();
	const VERB_CHOICES = verbChoices();

	const narrowing = $derived({
		kind: kind === ANY ? undefined : kind,
		verb: verb === ANY ? undefined : verb,
		decisions: showing === DECISIONS ? true : undefined
	});

	let offset = $state(0);

	async function readPage(at: number, problem: string = COPY.cannotLoad): Promise<void> {
		reading = true;
		failed = null;
		try {
			let page = await readLedger({ ...narrowing, limit: PAGE, offset: at });
			if (at > 0 && at >= page.total) {
				at = Math.max(0, Math.floor((page.total - 1) / PAGE) * PAGE);
				page = await readLedger({ ...narrowing, limit: PAGE, offset: at });
			}
			events = page.items;
			total = page.total;
			offset = at;
			asked = true;
		} catch (error) {
			failed = faultOr(error, problem);
		} finally {
			reading = false;
		}
	}

	async function start(): Promise<void> {
		await readPage(0);
	}

	async function turnTo(at: number): Promise<void> {
		await readPage(Math.max(0, at), COPY.cannotLoadMore);
	}

	async function refresh(): Promise<void> {
		if (reading) return;
		const page = await readLedger({ ...narrowing, limit: PAGE, offset }).catch(() => null);
		if (page === null) return;
		events = page.items;
		total = page.total;
		failed = null;
		asked = true;
	}

	let undoing = $state<string | null>(null);

	function canUndo(event: LedgerEvent): boolean {
		return (
			(event.folded ?? 1) <= 1 &&
			!!event.receipt &&
			!event.receipt.reversed_at &&
			!event.receipt.final
		);
	}

	function canUndoAll(event: LedgerEvent): boolean {
		return (
			(event.folded ?? 1) > 1 &&
			(event.standing ?? 0) > 0 &&
			!!event.receipt &&
			!event.receipt.final
		);
	}

	function undone(event: LedgerEvent): boolean {
		if ((event.folded ?? 1) > 1) return !!event.receipt && (event.standing ?? 0) === 0;
		return !!event.receipt?.reversed_at;
	}

	function moreOf(event: LedgerEvent): string {
		return event.more ?? '';
	}

	let asking = $state<LedgerEvent | null>(null);
	let askingOpen = $state(false);

	function askToUndoEvery(event: LedgerEvent): void {
		if (undoing || !canUndoAll(event)) return;
		asking = event;
		askingOpen = true;
	}

	async function undoEvery(event: LedgerEvent): Promise<void> {
		if (undoing || !canUndoAll(event)) return;
		undoing = event.id;
		try {
			const done = await undoAll(event.id, narrowing);
			toasts.show(done.said ?? COPY.undoneAll(done.undone, done.of));
			await reload();
		} catch (error) {
			toasts.show(COPY.notUndone, { tone: 'error', failure: error });
		} finally {
			undoing = null;
		}
	}

	async function undo(event: LedgerEvent): Promise<void> {
		if (undoing || !canUndo(event)) return;
		undoing = event.id;
		try {
			toasts.show(await undoAt({ kind: 'decision', id: event.id }, event));
			await reload();
		} catch (error) {
			toasts.show(COPY.notUndone, { tone: 'error', failure: error });
		} finally {
			undoing = null;
		}
	}

	type RunReport = components['schemas']['RunReportView'];

	function runOf(event: LedgerEvent): string | null {
		return event.report ?? null;
	}

	const reports = new SvelteMap<string, RunReport>();
	let reportFailed = $state<string | null>(null);
	let reportCopied = $state<string | null>(null);

	async function toggleReport(run: string): Promise<void> {
		reportFailed = null;
		if (reports.has(run)) {
			reports.delete(run);
			return;
		}
		await readReport(run);
	}

	async function readReport(run: string): Promise<void> {
		try {
			let asked: number;
			let report: RunReport;
			do {
				asked = vault.generation;
				report = await api.get<RunReport>(`/performance/runs/${encodeURIComponent(run)}/report`);
			} while (asked !== vault.generation);
			reports.set(run, report);
		} catch (error) {
			reportFailed = faultOr(error, COPY.cannotReport);
		}
	}

	$effect(() => {
		void vault.generation;
		untrack(() => {
			const open = [...reports.keys()];
			reports.clear();
			for (const run of open) void readReport(run);
		});
	});

	async function copyReport(run: string): Promise<void> {
		const text = reports.get(run)?.text;
		if (text === undefined) return;
		if (await copyText(text)) {
			reportCopied = run;
			reportFailed = null;
			setTimeout(() => (reportCopied = null), 2000);
		} else {
			reportFailed = COPY.blocked;
		}
	}

	function swapOf(event: LedgerEvent): string | null {
		if (event.verb !== 'swap_ended') return null;
		return event.subjects.find((one) => one.kind === 'swap')?.id ?? null;
	}

	const openReceipts = new SvelteSet<string>();

	function toggleReceipt(session: string): void {
		if (openReceipts.has(session)) openReceipts.delete(session);
		else openReceipts.add(session);
	}

	async function reload(): Promise<void> {
		await readPage(offset);
	}

	whenChanged(libraryChanges, () => void refresh());

	const key = $derived(JSON.stringify(narrowing));

	let anchor: HTMLElement | null = null;

	let box: HTMLElement | null = null;

	function scrollBox(): HTMLElement | null {
		if (anchor?.isConnected) {
			const found = scrollParent(anchor);
			if (found && found !== document.documentElement) box = found;
		}
		return box;
	}

	function keepPlace(element: HTMLElement): () => void {
		anchor = element;
		return () => {
			anchor = null;
			box = null;
		};
	}

	beforeNavigate(() => {
		const here = scrollBox();
		if (!here || !asked) return;
		places.set(key, { offset, at: here.scrollTop });
	});

	$effect(() => {
		if (events.length === 0) return;
		const on = offset;
		const here = scrollBox();
		untrack(() => places.set(key, { offset: on, at: places.get(key)?.at ?? 0 }));
		if (!here) return;

		const take = () => {
			if (asked) places.set(key, { offset, at: here.scrollTop });
		};
		here.addEventListener('pointerdown', take, true);
		here.addEventListener('keydown', take, true);
		return () => {
			here.removeEventListener('pointerdown', take, true);
			here.removeEventListener('keydown', take, true);
		};
	});

	onMount(() => {
		const place = places.get(key);
		if (!place || (place.offset === 0 && place.at <= 0)) {
			void start();
			return;
		}
		void readPage(place.offset).finally(() => {
			void tick().then(() => {
				const here = scrollBox();
				if (!here || place.at <= 0) return;
				here.scrollTop = place.at;
			});
		});
	});
</script>

<SettingGroup id="activity.history" heading={COPY.all.name} help={COPY.all.help} />

{#snippet chooser(
	said: { label: string; help: string },
	value: string,
	options: { value: string; label: string }[],
	chosen: (next: string) => void
)}
	<Select
		label={said.label}
		{value}
		{options}
		onValueChange={(next) => {
			chosen(next);
			void start();
		}}
	/>
{/snippet}

<div class="filters" id="activity.saved" {@attach keepPlace}>
	<Tooltip label={COPY.type.help}>
		<span>{@render chooser(COPY.type, kind, KIND_CHOICES, (next) => (kind = next))}</span>
	</Tooltip>
	<Tooltip label={COPY.action.help}>
		<span id="activity.runs">
			{@render chooser(COPY.action, verb, VERB_CHOICES, (next) => (verb = next))}
		</span>
	</Tooltip>
	<Tooltip label={COPY.show.help}>
		<span id="activity.decisions">
			{@render chooser(COPY.show, showing, SHOW_CHOICES, (next) => (showing = next))}
		</span>
	</Tooltip>
</div>

{#if failed}
	<Note tone="caution">{failed}</Note>
{/if}
{#if reportFailed}
	<Note tone="caution">{reportFailed}</Note>
{/if}

{#if !asked}
	{#if !failed}<Skeleton lines={6} />{/if}
{:else if events.length === 0}
	{#if kind === ANY && verb === ANY && showing === EVERYTHING}
		<Empty scope="page" icon="history" title={COPY.emptyTitle}>{COPY.empty}</Empty>
	{:else}
		<Empty scope="page" icon="history" title={COPY.noMatchTitle}>
			{COPY.noMatch}
		</Empty>
	{/if}
{:else}
	{#key phoneWidth.yes}
		<DataRows
			items={events}
			key={(one) => one.id}
			label={COPY.list}
			columns={phoneWidth.yes ? HISTORY_CARD : HISTORY_COLUMNS}
			edges
		>
			{#snippet row(one)}
				<DataRow compact cells={phoneWidth.yes ? { what } : { what, act, at }} />
				{#snippet what()}
					<div class="what" class:taken-back={undone(one)} class:stilled={!!one.still}>
						{#if one.still}
							<span class="still">
								<Thumb
									kind={one.still.kind}
									id={one.still.id}
									href={one.still.href}
									art={one.still.art}
								/>
							</span>
						{/if}
						<span class="said">
							<HistorySentence
								pieces={one.pieces}
								detail={one.detail}
								quiet={undone(one)}
								files={one.files
									? {
											of: one.id,
											total: one.files,
											more: async (offset) => (await pressFiles(one.id, offset)).items
										}
									: null}
							/>
							{#if !undone(one) && (one.more_pieces ?? []).length > 0}
								<span class="since"><HistorySentence pieces={one.more_pieces ?? []} /></span>
							{:else if !undone(one) && moreOf(one)}
								<span class="since">{moreOf(one)}</span>
							{/if}
							{#if undone(one) && one.receipt?.taken_back}
								<span class="since">{one.receipt.taken_back}</span>
							{/if}
						</span>
					</div>
					{#if phoneWidth.yes}
						<span class="under">{@render act()}{@render at()}</span>
					{/if}
					{#if runOf(one) && reports.has(runOf(one) ?? '')}
						<pre class="report">{reports.get(runOf(one) ?? '')?.text}</pre>
						{#if reports.get(runOf(one) ?? '')?.hidden_left_out}
							<div class="left-out">
								<p>{COPY.hiddenLeftOut}</p>
								<UnlockButton />
							</div>
						{/if}
					{/if}
					{#if swapOf(one) && openReceipts.has(swapOf(one) ?? '')}
						<div class="receipt"><SwapReceipt sessionId={swapOf(one) ?? ''} /></div>
					{/if}
				{/snippet}
				{#snippet at()}
					<Tooltip label={exactly(one.at)}>
						<span class="at">{onRecord(one.at)}</span>
					</Tooltip>
				{/snippet}
				{#snippet act()}
					<span class="acts">
						{#if runOf(one)}
							{@const run = runOf(one) ?? ''}
							{#if reports.has(run)}
								<Button icon="content_copy" onclick={() => void copyReport(run)}>
									{reportCopied === run ? COPY.copied : COPY.copyReport}
								</Button>
							{/if}
							<Button aria-expanded={reports.has(run)} onclick={() => void toggleReport(run)}>
								{reports.has(run) ? COPY.hideReport : COPY.showReport}
							</Button>
						{/if}
						{#if swapOf(one)}
							{@const session = swapOf(one) ?? ''}
							<Button
								aria-expanded={openReceipts.has(session)}
								onclick={() => toggleReceipt(session)}
							>
								{openReceipts.has(session) ? COPY.hideReceipt : COPY.showReceipt}
							</Button>
						{/if}
						{#if canUndo(one)}
							<Button
								icon="undo"
								disabled={momentary(undoing !== null)}
								onclick={() => void undo(one)}
							>
								{undoing === one.id ? COPY.undoing : COPY.undo}
							</Button>
						{:else if canUndoAll(one)}
							<Button
								icon="undo"
								disabled={momentary(undoing !== null)}
								onclick={() => askToUndoEvery(one)}
							>
								{undoing === one.id ? COPY.undoing : COPY.undoAll}
							</Button>
						{/if}
					</span>
				{/snippet}
			{/snippet}
		</DataRows>
	{/key}

	{#if total > PAGE}
		<Pager
			{offset}
			shown={events.length}
			{total}
			noun="lines"
			perPage={PAGE}
			onfirst={() => void turnTo(0)}
			onprevious={() => void turnTo(offset - PAGE)}
			onnext={() => void turnTo(offset + PAGE)}
			onlast={() => void turnTo(Math.floor((total - 1) / PAGE) * PAGE)}
			onjump={(position) => void turnTo(Math.floor((position - 1) / PAGE) * PAGE)}
		/>
	{/if}
{/if}

<ConfirmDialog
	bind:open={askingOpen}
	title={COPY.undoAllAsk(asking?.standing ?? 0)}
	consequence={COPY.undoAllSays}
	confirmLabel={COPY.undoAll}
	destructive={false}
	onconfirm={() => {
		const event = asking;
		asking = null;
		if (event) void undoEvery(event);
	}}
/>

<style>
	.filters {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-4);
		margin-block-end: var(--space-4);
	}

	.what {
		margin: 0;
		font: var(--text-body-sm);
		white-space: normal;
		overflow-wrap: anywhere;
	}

	.what.stilled {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.still {
		flex: none;
	}

	.still :global(img),
	.still :global(.stand-in) {
		inline-size: var(--control-height);
		block-size: var(--control-height);
	}

	.said {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.since {
		color: var(--sift-ink-3);
	}

	.taken-back {
		color: var(--sift-ink-3);
	}

	.under {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
		margin-block-start: var(--space-1);
	}

	.acts {
		display: flex;
		flex-wrap: wrap;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
	}

	.under .acts {
		display: contents;
	}

	.at {
		color: var(--sift-ink-3);
		font: var(--text-data);
		white-space: nowrap;
	}

	.receipt {
		margin-block-start: var(--space-2);
		white-space: normal;
	}

	.report {
		margin: var(--space-2) 0 0;
		padding-inline-start: var(--space-3);
		border-inline-start: 2px solid var(--sift-line);
		color: var(--sift-ink-2);
		font: var(--text-data);
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}

	.left-out {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
		margin: var(--space-2) 0 0;
		padding-inline-start: calc(var(--space-3) + 2px);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.left-out p {
		margin: 0;
	}
</style>
