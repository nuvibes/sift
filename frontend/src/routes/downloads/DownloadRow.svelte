<script lang="ts" module>
	import type { Column } from '$lib/components/common/DataRows.svelte';

	const PICK: Column = { id: 'pick', width: '20px' };
	const MARK: Column = { id: 'mark', width: '28px' };
	const NAME: Column = { id: 'name', width: 'minmax(0, 1fr)' };
	const LEAD: readonly Column[] = [PICK, MARK, NAME];

	export const DETAIL_FROM = LEAD.indexOf(NAME) + 1;

	export function downloadColumns(narrow: boolean): readonly Column[] {
		if (narrow) return LEAD;
		return [
			...LEAD,
			{ id: 'status', width: '9rem' },
			{ id: 'size', width: '8rem', align: 'end' },
			{ id: 'when', width: '7.5rem', align: 'end' },
			{ id: 'fix', width: '10.5rem', align: 'end' }
		];
	}

	export const DOWNLOAD_ACTIONS = 'calc(4 * var(--control-height-sm) + 3 * var(--space-1))';

	export const PHONE_ACTIONS = 'calc(2 * var(--control-height-sm) + var(--space-1))';
</script>

<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { exactly, sayWhen } from '$lib/shell/when';
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import { linkMarks } from '$lib/entity/entity-picture';
	import { markMissing, markOf } from './marks.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import Icon from '$lib/components/Icon.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import DownloadDetail, { detailOffers } from './DownloadDetail.svelte';
	import PressSize from '$lib/components/common/PressSize.svelte';
	import { givePressSize } from '$lib/components/common/press-size';
	import { copyText } from '$lib/shell/clipboard';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { goto } from '$app/navigation';
	import { canCancel, canPause, canResume, type DownloadItem } from './queue.svelte';
	import { size, sizeOf } from '$lib/library/facts';
	import { badgeOf, domainOf, howLong, shorten } from './row-words';

	interface Props {
		item: DownloadItem;
		now: number;
		selected?: boolean;
		onselect?: (id: string, on: boolean, event?: MouseEvent) => void;
		anySelected?: boolean;
		expanded?: boolean;
		onexpand?: (id: string) => void;
		oncookies?: (site: string) => void;
		oncancel?: (id: string) => void;
		onpause?: (id: string) => void;
		onresume?: (id: string) => void;
		onretry?: (id: string) => void;
		onfirst?: (id: string) => void;
		onanyway?: (id: string) => void;
		onremove?: (id: string) => void;
		onopen?: (assetId: string) => void;
		narrow?: boolean;
		phone?: boolean;
	}

	let {
		item,
		now,
		selected = false,
		onselect,
		anySelected = false,
		expanded = false,
		onexpand,
		oncookies,
		oncancel,
		onpause,
		onresume,
		onretry,
		onfirst,
		onanyway,
		onremove,
		onopen,
		narrow = false,
		phone = false
	}: Props = $props();

	givePressSize('small');

	const sentence = $derived(item.sentence ?? item.error ?? null);

	const badge = $derived(badgeOf(item.status));

	const where = $derived(item.site ?? item.site_name ?? domainOf(item.url) ?? 'Link');

	const whose = $derived(item.username ? `@${item.username}` : '');

	const settled = $derived(['done', 'duplicate'].includes(item.status));
	const gone = $derived(settled && !item.asset_id && Boolean(item.remembered_filename));

	const shownUrl = $derived(item.shown_url ?? item.url ?? '');

	const named = $derived.by(() => {
		const name = item.filename ?? item.remembered_filename;
		if (name) return name;
		const many = item.progress?.total_files ?? 0;
		if (many > 1) return `${counted(many)} files`;
		return shownUrl;
	});

	const shownName = $derived(shorten(named));

	const worthABar = $derived(
		item.progress != null &&
			((item.progress.total_bytes ?? 0) > 1_000_000 ||
				(item.progress.seconds_left ?? 0) > 10 ||
				(item.progress.total_files ?? 0) > 1)
	);

	const running = $derived(item.status === 'running');
	const held = $derived(item.status === 'paused');

	const barValue = $derived(
		item.progress?.total_bytes ? (item.progress.done_bytes / item.progress.total_bytes) * 100 : null
	);

	const showBar = $derived(
		(running && (worthABar || item.progress == null)) || (held && barValue !== null)
	);

	const amount = $derived.by(() => {
		const going = item.progress;
		if (!going) return '';
		if (going.total_files && going.total_files > 1) {
			return `${going.done_files} of ${counted(going.total_files)} files`;
		}
		if (going.total_bytes) {
			return going.total_is_estimated
				? `${size(going.done_bytes)} of about ${size(going.total_bytes)}`
				: (sizeOf(going.done_bytes, going.total_bytes) ?? '');
		}
		return size(going.done_bytes) ?? '';
	});

	const place = $derived.by(() => {
		const at = item.position ?? null;
		if (at === null || at < 1) return '';
		return at === 1 ? 'next in line' : `${at - 1} ahead`;
	});

	const sizeSaid = $derived.by(() => {
		if (running) return amount;
		if (held) return amount ? `${amount} kept` : '';
		if (settled && item.size_bytes) return size(item.size_bytes);
		return '';
	});

	const when = $derived.by(() => {
		const going = item.progress;
		if (running && going) {
			if (going.seconds_left) return howLong(going.seconds_left);
			return going.bytes_per_second ? `${size(going.bytes_per_second)}/s` : '';
		}
		if (item.status === 'queued') return place;
		if (held) return sayWhen(item.created_at, now);
		return sayWhen(item.finished_at ?? item.created_at, now);
	});

	const whenAt = $derived.by((): number | null => {
		if (running && item.progress) return null;
		if (item.status === 'queued') return null;
		if (held) return item.created_at;
		return item.finished_at ?? item.created_at;
	});

	const lost = $derived(item.files_left_out ?? 0);
	const leftOut = $derived.by(() => {
		const offered = item.files_offered ?? 0;
		if (!settled || lost < 1 || offered < lost) return '';
		const which = lost === 1 && item.left_out_name ? item.left_out_name : counted(lost);
		return `${counted(offered - lost)} of ${counted(offered)} files, ${which} left out`;
	});
	const listsLeftOut = $derived(lost > 1 && Boolean(item.left_out_name) && !expanded);

	const refused = $derived(settled ? (item.reads_refused ?? '') : '');

	const waiting = $derived(
		item.status === 'queued' || item.status === 'running' ? (item.waiting ?? '') : ''
	);

	const via = $derived.by(() => {
		if (!item.via) return null;
		if (item.via.toLowerCase() === 'direct') return null;
		return `through ${item.via}`;
	});

	const rawFailure = $derived.by(() => {
		const parts: string[] = [];
		if (item.error_code) parts.push(item.error_code);
		const host = domainOf(item.url);
		if (host) parts.push(`from ${host}`);
		return parts.length > 0 ? parts.join(' ') : null;
	});

	const failing = $derived(item.status === 'failed' || item.status === 'blocked');

	const stoppable = $derived(canCancel(item));
	const removable = $derived(
		['done', 'failed', 'canceled', 'skipped', 'duplicate'].includes(item.status)
	);
	const openable = $derived(Boolean(item.asset_id) && !gone);

	const door = $derived(openable && onopen ? item.asset_id : null);

	const marks = $derived(item.url ? linkMarks(item.url, item.site) : []);
	const mark = $derived(markOf(marks[0]));

	let asking = $state(false);

	function copyLink() {
		void copyText(item.url ?? '').then((landed) => {
			if (landed) toasts.show('Link copied', { tone: 'success' });
		});
	}

	const losesBytes = $derived(running || held);

	function cancel() {
		if (losesBytes) {
			asking = true;
			return;
		}
		oncancel?.(item.id);
	}

	const cancelConsequence = $derived(
		`${size(item.progress?.done_bytes ?? 0)} of ${named} downloaded. Canceling deletes this, and Try again starts from the beginning.`
	);

	const verbs = $derived.by<Verb[]>(() => {
		const built: Verb[] = [];
		pushChangeVerbs(built);
		pushOtherVerbs(built);
		return built;
	});

	function pushChangeVerbs(built: Verb[]): void {
		if (item.status === 'blocked' && oncookies && (item.site_key ?? item.site)) {
			built.push({
				id: 'cookies',
				label: 'Add cookies',
				icon: 'cookie',
				group: 'change',
				run: () => oncookies?.(item.site_key ?? item.site ?? '')
			});
		}
		if (item.status === 'queued' && onfirst) {
			built.push({
				id: 'first',
				label: 'Move to the front',
				icon: 'arrow_upward',
				group: 'change',
				run: () => onfirst?.(item.id)
			});
		}
		if (canPause(item) && onpause) {
			built.push({
				id: 'pause',
				label: 'Pause',
				icon: 'pause',
				group: 'change',
				run: () => onpause?.(item.id)
			});
		}
		if (canResume(item) && onresume) {
			built.push({
				id: 'resume',
				label: 'Resume',
				icon: 'play_arrow',
				group: 'change',
				run: () => onresume?.(item.id)
			});
		}
		if (stoppable && oncancel) {
			built.push({ id: 'cancel', label: 'Cancel', icon: 'close', group: 'change', run: cancel });
		}
		if (['failed', 'canceled'].includes(item.status) && onretry) {
			built.push({
				id: 'retry',
				label: 'Try again',
				icon: 'sync',
				group: 'change',
				run: () => onretry?.(item.id)
			});
		}
	}

	function pushOtherVerbs(built: Verb[]): void {
		if (openable && onopen) {
			built.push({
				id: 'open',
				label: 'Open',
				icon: 'visibility',
				group: 'open',
				run: () => onopen?.(item.asset_id ?? '')
			});
		}
		if (item.status === 'quarantined') {
			built.push({
				id: 'quarantine',
				label: 'Open quarantine',
				icon: 'visibility',
				group: 'open',
				run: () => void goto('/organize/quarantine')
			});
		}
		if (['skipped', 'duplicate'].includes(item.status) && onanyway) {
			built.push({
				id: 'anyway',
				label: 'Download anyway',
				icon: 'download',
				group: 'change',
				run: () => onanyway?.(item.id)
			});
		}
		if (item.url) {
			built.push({
				id: 'link',
				label: 'Copy link',
				icon: 'link',
				group: 'keep',
				singleOnly: true,
				run: copyLink
			});
		}
		if (removable && onremove) {
			built.push({
				id: 'remove',
				label: 'Remove from the list',
				icon: 'delete',
				destructive: true,
				run: () => onremove?.(item.id)
			});
		}
	}

	const ON_ROW = ['pause', 'resume', 'cancel', 'first', 'link'];
	const glyphs = $derived(
		ON_ROW.map((id) => verbs.find((verb) => verb.id === id))
			.filter((verb): verb is Verb => verb !== undefined)
			.filter((verb) => verb.id !== fix?.id)
			.slice(0, 2)
	);

	const FIX_ORDER = ['cookies', 'resume', 'retry', 'anyway', 'quarantine'];

	const inDetail = $derived(
		expanded
			? detailOffers(item, sentence, {
					cookies: oncookies !== undefined,
					retry: onretry !== undefined,
					resume: onresume !== undefined
				})
			: new Set<string>()
	);

	const fix = $derived.by(() => {
		for (const id of FIX_ORDER) {
			if (id === 'anyway' && item.status === 'duplicate') continue;
			const found = verbs.find((verb) => verb.id === id);
			if (found) return found;
		}
		return null;
	});

	function typed(event: KeyboardEvent) {
		if (event.ctrlKey || event.metaKey || event.altKey) return;
		if (event.key === 'p' || event.key === 'P') {
			if (canPause(item) && onpause) {
				event.preventDefault();
				onpause(item.id);
			} else if (canResume(item) && onresume) {
				event.preventDefault();
				onresume(item.id);
			}
			return;
		}
		if (event.key !== 'Delete') return;
		if (stoppable && oncancel) {
			event.preventDefault();
			cancel();
			return;
		}
		if (removable && onremove) {
			event.preventDefault();
			onremove(item.id);
		}
	}
</script>

{#snippet cellPick()}
	<span class="tick" class:shown={selected || anySelected}>
		{#if onselect}
			<Checkbox
				state={selected ? 'on' : 'off'}
				label={`Select ${named}`}
				onchange={(next, event) => onselect?.(item.id, next === 'on', event)}
			/>
		{/if}
	</span>
{/snippet}

{#snippet cellMark()}
	<span class="mark">
		<Avatar
			src={mark}
			instead={marks[1] ?? null}
			name={where}
			mark
			bare
			onfailed={() => markMissing(mark)}
		/>
	</span>
{/snippet}

{#snippet cellName()}
	<span class="text">
		<span class="what">
			{#if door}
				<span class="named door"><AssetLink id={door}>{shownName}</AssetLink></span>
			{:else}
				<span class="named" class:gone>{shownName}</span>
			{/if}
		</span>

		{#if showBar}
			<ProgressBar
				value={barValue}
				paused={held}
				label={held
					? `${named}: paused, ${amount} kept`
					: `${named}: ${amount || 'waiting for the Site'}`}
			/>
		{/if}

		<span class="under">
			{#if failing && sentence && !expanded}
				<span class="why">{sentence}</span>
			{:else}
				{#if item.site_id && !gone}
					<a class="where" href={`/sites/${item.site_id}`}>{where}</a>
				{:else}
					<span class="where" class:gone>{where}</span>
				{/if}
				{#if whose}
					{#if item.person_id && !gone}
						<a class="whose" href={`/people/${item.person_id}`}>{whose}</a>
					{:else}
						<span class="whose" class:gone>{whose}</span>
					{/if}
				{/if}
				{#if via}
					<span class="whose">{via}</span>
				{/if}
				{#if leftOut}
					<span class="whose left-out">{leftOut}</span>
					{#if listsLeftOut && onexpand}
						<Button tone="link" onclick={() => onexpand?.(item.id)}>Show which</Button>
					{/if}
				{/if}
			{/if}
		</span>
		{#if refused}<span class="whose refused">{refused}</span>{/if}
		{#if waiting}<span class="whose held-why">{waiting}</span>{/if}
	</span>
{/snippet}

{#snippet cellStatus()}
	<span class="status"><Badge {...badge} /></span>
{/snippet}

{#snippet cellSize()}
	{#if sizeSaid}<span class="size">{sizeSaid}</span>{/if}
{/snippet}

{#snippet cellWhen()}
	<span class="when" data-live>
		{#if when && whenAt !== null}
			<Tooltip label={exactly(whenAt)}><span class="second">{when}</span></Tooltip>
		{:else if when}
			<span class="second">{when}</span>
		{/if}
	</span>
{/snippet}

{#snippet cellFix()}
	<span class="fix">
		{#if fix && !inDetail.has(fix.id)}
			<Button
				tone="secondary"
				icon={fix.icon}
				iconFilled={fix.filled ?? false}
				onclick={() => fix?.run?.([item.id])}
			>
				{fix.label}
			</Button>
		{/if}
	</span>
{/snippet}

{#snippet cellNameNarrow()}
	<span class="stacked">
		{@render cellName()}
		<span class="facts">
			{@render cellStatus()}
			{@render cellSize()}
			{@render cellWhen()}
			{@render cellFix()}
		</span>
	</span>
{/snippet}

{#snippet glyphActions()}
	<span class="controls">
		{#each glyphs as verb (verb.id)}
			<Tooltip label={verb.label}>
				<Button tone="ghost" onclick={() => verb.run?.([item.id])} aria-label={verb.label}>
					<Icon name={verb.icon} size={16} />
				</Button>
			</Tooltip>
		{/each}
	</span>
{/snippet}

<DataRow
	{verbs}
	ids={[item.id]}
	menuLabel={`More for ${named}`}
	label={named}
	onpress={onexpand ? () => onexpand?.(item.id) : undefined}
	expanded={onexpand ? expanded : undefined}
	ontoggle={onexpand ? () => onexpand?.(item.id) : undefined}
	toggleLabel={named}
	onkeys={typed}
	cells={narrow
		? { pick: cellPick, mark: cellMark, name: cellNameNarrow }
		: {
				pick: cellPick,
				mark: cellMark,
				name: cellName,
				status: cellStatus,
				size: cellSize,
				when: cellWhen,
				fix: cellFix
			}}
	actions={glyphs.length > 0 && !phone ? glyphActions : undefined}
>
	{#snippet expansion()}
		{#if expanded}
			<div class="opened" style:grid-column={`${DETAIL_FROM} / -1`}>
				<PressSize size={undefined}>
					<DownloadDetail
						{item}
						{now}
						{sentence}
						raw={rawFailure}
						{oncookies}
						{onretry}
						{onresume}
						{onopen}
						{gone}
					/>
				</PressSize>
			</div>
		{/if}
	{/snippet}
</DataRow>

{#if asking}
	<ConfirmDialog
		bind:open={asking}
		title="Cancel this download?"
		consequence={cancelConsequence}
		confirmLabel="Cancel download"
		cancelLabel="Keep downloading"
		onconfirm={() => oncancel?.(item.id)}
	/>
{/if}

<style>
	.opened {
		min-inline-size: 0;
	}

	.gone {
		text-decoration: line-through;
		color: var(--sift-ink-3);
	}

	.tick {
		display: inline-flex;
		opacity: 0;
		transition: opacity var(--dur-instant) var(--ease);
	}

	.tick.shown,
	:global(.row:hover) .tick,
	:global(.row:focus-within) .tick {
		opacity: 1;
	}

	@media (hover: none) {
		.tick {
			opacity: 1;
		}
	}

	.mark {
		display: block;
		inline-size: 100%;
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
	}

	.text {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		min-inline-size: 0;
	}

	.what {
		display: flex;
		align-items: center;
		min-inline-size: 0;
		color: var(--sift-ink);
		font: var(--text-body);
	}

	.named {
		overflow: hidden;
		font-weight: 600;
		text-overflow: ellipsis;
	}

	.door :global(.asset-link) {
		color: inherit;
	}

	.fix {
		display: flex;
		justify-content: flex-end;
	}

	.controls {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.stacked {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.facts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-1) var(--space-3);
	}

	.stacked .named {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		white-space: normal;
		overflow-wrap: anywhere;
	}

	.facts .fix {
		justify-content: flex-start;
	}

	.under {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
		overflow: hidden;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		white-space: nowrap;
		text-overflow: ellipsis;
	}

	.where {
		color: inherit;
		text-decoration: none;
		transition: color var(--dur-instant) var(--ease);
	}

	a.where:hover {
		color: var(--sift-ink);
		text-decoration: underline;
	}

	a.where:focus-visible,
	a.whose:focus-visible {
		outline: none;
		border-radius: var(--radius-sm);
		box-shadow: var(--focus-ring);
	}

	.whose {
		color: var(--sift-ink-3);
		text-decoration: none;
		transition: color var(--dur-instant) var(--ease);
	}

	a.whose:hover {
		color: var(--sift-ink);
		text-decoration: underline;
	}

	.why {
		overflow: hidden;
		color: var(--sift-bad-text);
		text-overflow: ellipsis;
	}

	.status {
		display: flex;
		min-inline-size: 0;
	}

	.size,
	.second {
		display: block;
		overflow: hidden;
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.size {
		color: var(--sift-ink);
	}

	.second {
		color: var(--sift-ink-3);
	}

	.when {
		display: flex;
		justify-content: flex-end;
		min-inline-size: 0;
	}

	.left-out {
		color: var(--sift-warn);
	}

	.refused,
	.held-why {
		font: var(--text-body-sm);
	}
</style>
