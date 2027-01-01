<script lang="ts">
	import Pressable from '$lib/components/common/Pressable.svelte';
	import { pressOnCard } from '$lib/components/common/card-press';
	import type { Snippet } from 'svelte';
	import { coverUrl } from '$lib/entity/art';
	import type { Frame } from '$lib/entity/cover-frame';
	import { faceCoverUrl } from '$lib/people/faces.svelte';
	import { creatorArt } from '$lib/entity/creator-art.svelte';
	import { dropOffer, type AimedAt } from '$lib/library/aimed-drop.svelte';
	import { vaultPrompt } from '$lib/shell/vault.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import PickMark from '$lib/components/common/PickMark.svelte';
	import { swapMode, type SwapKind } from '$lib/swap/mode.svelte';
	import { cardSweep, SWAP_ID, SWAP_KIND, SWAP_NAME, SWAP_REFUSED } from '$lib/swap/sweep.svelte';
	import { sayRefused, type RefusedMark } from '$lib/swap/refused';
	import { THING_WORDS } from '$lib/swap/requests';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import Heart from '$lib/components/common/Heart.svelte';
	import RatingChip from '$lib/components/common/RatingChip.svelte';
	import SharingMark from '$lib/components/common/SharingMark.svelte';
	import { TILE_ID } from '$lib/components/common/tile-gesture.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Withheld from '$lib/components/common/Withheld.svelte';
	import TargetEdge from '$lib/components/common/TargetEdge.svelte';
	import EntityCounts from './EntityCounts.svelte';
	import EntityLine from './EntityLine.svelte';
	import NetworkMark from './NetworkMark.svelte';
	import { cellSaid, type CountCell } from './entity-counts';
	import { joinCounts } from '$lib/entity/entity-counts';

	interface Props {
		href: string;
		name: string;
		sites?: readonly { name: string; src: string }[];
		coverAssetId?: string | null;
		coverUploadId?: string | null;
		coverAtMs?: number | null;
		coverFrame?: Frame | null;
		creatorName?: string | null;
		siteName?: string | null;
		siteIcon?: string | boolean | null;
		coverTrackId?: string | null;
		art?: string | null;
		detail?: string;
		counts?: readonly CountCell[];
		glyph?: IconName;
		shared?: boolean;
		restricted?: boolean;
		shared_here?: boolean;
		restricted_here?: boolean;
		guests_off?: boolean;
		hidden?: boolean;
		onsharing?: () => void;
		onhidden?: () => void;
		favorite?: boolean;
		rating?: number | null;
		pinned?: boolean;
		pmvCreator?: boolean;
		locked?: boolean;
		onfavorite?: (favorite: boolean) => void;
		onrate?: (rating: number | null) => void;
		dropping?: boolean;
		droppingKind?: AimedAt;
		menu?: Snippet;
		selected?: boolean;
		id?: string;
		onpressstart?: (event: PointerEvent) => void;
		onpressend?: () => void;
		onclickcapture?: (event: MouseEvent) => void;
		picked?: boolean;
		onpick?: () => void;
		swapAs?: { kind: SwapKind; id: string; refused?: RefusedMark | null };
		beneath?: Snippet;
		byline?: Snippet;
		row?: boolean;
	}

	let {
		href,
		name,
		sites = [],
		coverAssetId = null,
		coverUploadId = null,
		coverAtMs = null,
		coverFrame = null,
		creatorName = null,
		siteName = null,
		siteIcon = false,
		coverTrackId = null,
		art = null,
		detail = '',
		counts = [],
		shared = false,
		restricted = false,
		shared_here = undefined,
		restricted_here = undefined,
		guests_off = false,
		hidden = false,
		onsharing,
		onhidden,
		favorite = undefined,
		rating = undefined,
		pinned = false,
		pmvCreator = false,
		locked = false,
		onfavorite,
		onrate,
		dropping = false,
		droppingKind = undefined,
		menu,
		selected = false,
		id = undefined,
		onpressstart,
		onpressend,
		onclickcapture,
		picked: pickedHere = false,
		onpick: onpickHere = undefined,
		swapAs = undefined,
		beneath,
		byline,
		glyph = undefined,
		row = false
	}: Props = $props();

	const called = $derived(
		swapAs && swapAs.kind in THING_WORDS
			? THING_WORDS[swapAs.kind as keyof typeof THING_WORDS][0]
			: undefined
	);
	const swapping = $derived(Boolean(swapAs && swapMode.on));
	const refused = $derived(swapping && swapAs?.refused ? swapAs.refused : null);
	const picked = $derived(
		swapAs && swapping ? !refused && swapMode.has(swapAs.kind, swapAs.id) : pickedHere
	);
	const onpick = $derived(
		swapAs && swapping
			? refused
				? () => sayRefused(swapAs.kind as 'person' | 'site' | 'tag', swapAs.id, name, refused)
				: () => void swapMode.toggle({ kind: swapAs.kind, id: swapAs.id, name })
			: onpickHere
	);

	const within = $derived(counts.find((cell) => cell.id === 'sites_within')?.count ?? 0);
	const cells = $derived(counts.filter((cell) => cell.id !== 'sites_within'));

	const sitesSaid = $derived(cells.find((cell) => cell.id === 'sites'));
	const said = $derived(joinCounts(detail, (sitesSaid && cellSaid(sitesSaid)) || ''));

	const pickSaid = $derived(
		refused
			? `See why you can't add ${name} to the Swap`
			: swapping
				? `Add ${name} to the Swap`
				: `Filter the files to ${name}`
	);

	const picture = $derived(
		coverUploadId
			? coverUrl(href, art, { uploadId: coverUploadId, frame: coverFrame })
			: coverAssetId && coverTrackId
				? faceCoverUrl(coverTrackId, art)
				: coverAssetId
					? coverUrl(href, art, { assetId: coverAssetId, atMs: coverAtMs, frame: coverFrame })
					: creatorName && creatorArt.has(creatorName)
						? `/api/creator-art/${encodeURIComponent(creatorName)}`
						: siteIcon
							? coverUrl(href, art, { icon: typeof siteIcon === 'string' ? siteIcon : null })
							: null
	);

	const pictureIsTheShippedLogo = $derived(
		!coverUploadId &&
			!coverAssetId &&
			!(creatorName && creatorArt.has(creatorName)) &&
			Boolean(siteIcon)
	);

	const insteadOf = $derived(
		coverAssetId && !coverTrackId ? `/api/assets/${encodeURIComponent(coverAssetId)}/thumb` : null
	);

	const hearted = $derived(favorite === true);
	const rated = $derived(typeof rating === 'number' && rating > 0);

	const sweepable = $derived(onclickcapture && id ? { [TILE_ID]: id } : {});

	const offered = $derived(
		swapping && swapAs && id
			? {
					[SWAP_KIND]: swapAs.kind,
					[SWAP_ID]: swapAs.id,
					[SWAP_NAME]: name,
					...(refused ? { [SWAP_REFUSED]: refused } : {})
				}
			: {}
	);
	const pressStarted = (event: PointerEvent) => {
		if (!(swapping && id)) return onpressstart?.(event);
		if (!refused) cardSweep.pressStart(id, event);
	};
	const pressEnded = () => (swapping ? cardSweep.pressEnd() : onpressend?.());
	const clickCaught = (event: MouseEvent) => {
		if (!(swapping && id)) return onclickcapture?.(event);
		if (refused) return;
		if (cardSweep.clicked(id, event)) event.stopPropagation();
	};

	const pictureIsTheCreatorsOwn = $derived(
		!coverUploadId && !coverAssetId && Boolean(creatorName && creatorArt.has(creatorName))
	);
	const pictureIsAMark = $derived(
		siteName
			? Boolean(coverUploadId || coverAssetId || siteIcon)
			: pictureIsTheShippedLogo || pictureIsTheCreatorsOwn
	);
</script>

{#snippet cover()}
	<Avatar
		src={picture}
		instead={insteadOf}
		{name}
		shape="portrait"
		mark={pictureIsAMark}
		{glyph}
		lazy
	/>
	<span
		class="scrim"
		class:holds={favorite !== undefined || rating !== undefined}
		class:held={hearted || rated}
	></span>
	{#if sites.length > 0}
		<span class="sites" aria-hidden="true">
			{#each sites as site (site.name)}
				<img class="site-mark" src={site.src} alt="" loading="lazy" decoding="async" />
			{/each}
		</span>
	{/if}
{/snippet}

{#snippet card()}
	<!-- svelte-ignore a11y_no_static_element_interactions: the card's own controls are still the
	focusable things here; these only observe or hand on a press. -->
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<div
		{...sweepable}
		{...offered}
		class="card"
		class:row
		class:dropping
		class:selected
		onpointerdown={pressStarted}
		onpointerup={pressEnded}
		onpointercancel={pressEnded}
		onpointerleave={pressEnded}
		onclickcapture={onclickcapture ? clickCaught : undefined}
		onclick={(event) => pressOnCard(event, onpick ? () => onpick?.() : href)}
	>
		{#if dropping}
			<span class="taking" aria-hidden="true">
				<TargetEdge radius="tile" />
				<span>{droppingKind ? dropOffer(droppingKind) : 'Drop to add'}</span>
			</span>
		{/if}
		{#if row}
			<EntityLine
				what={called}
				{href}
				{name}
				src={picture}
				instead={insteadOf}
				mark={pictureIsAMark}
				{glyph}
				{said}
				{shared}
				{restricted}
				{shared_here}
				{restricted_here}
				{guests_off}
				{hidden}
				{pinned}
				favorite={hearted}
				{pmvCreator}
				{selected}
				press={onpick ? { called: pickSaid, run: onpick, on: picked } : undefined}
				purpose={refused ? 'refused' : picked ? (swapping ? 'swap' : 'filter') : null}
			/>
		{:else}
			{#if onpick}
				<Pressable
					class="face"
					feedback="none"
					radius="md"
					aria-pressed={picked}
					aria-label={pickSaid}
					onclick={onpick}
				>
					{@render cover()}
					{#if refused}
						<PickMark purpose="refused" />
					{:else if picked}
						<PickMark purpose={swapping ? 'swap' : 'filter'} />
					{/if}
				</Pressable>
			{:else}
				<a {href} class="face" tabindex="-1" aria-hidden="true">
					{@render cover()}
				</a>
			{/if}
			{#if selected}
				<span class="selected-check"><Icon name="check" size={16} label="Selected" /></span>
			{/if}

			<div class="body">
				<Tooltip label={name} placement="top" stretch>
					<a {href} class="name">
						<span class="whole">{name}</span>
					</a>
				</Tooltip>
				{@render byline?.()}
				<span class="under">
					{#if detail}<span class="detail">{detail}</span>{/if}
					{#if within > 0}<span class="detail network"><NetworkMark count={within} /></span>{/if}
					<SharingMark
						what={called}
						{shared}
						{restricted}
						{shared_here}
						{restricted_here}
						{guests_off}
						{hidden}
						onopen={onsharing}
						{onhidden}
					/>
					{#if pinned}
						<Tooltip label="Pinned to the top" placement="top">
							<span class="pinned"><Icon name="keep" size={14} /></span>
						</Tooltip>
					{/if}
				</span>

				<EntityCounts {name} {cells} fold={href} />
				{#if beneath}
					{@render beneath()}
				{/if}
			</div>

			{#if pmvCreator}
				<span class="creator-mark">
					<Tooltip label="PMV creator" placement="top">
						<Icon name="cinematic_blur" size={16} label="PMV creator" />
					</Tooltip>
				</span>
			{/if}

			{#if favorite !== undefined}
				<span class="judge heart-corner" class:set={hearted}>
					<Heart
						favorite={favorite ?? false}
						onchange={(next) => onfavorite?.(next)}
						size={18}
						grounded
					/>
				</span>
			{/if}
			{#if rating !== undefined}
				<span class="judge rating-corner" class:set={rated}>
					<RatingChip
						rating={rating ?? null}
						onchange={(next) => onrate?.(next)}
						size={18}
						label={name}
						grounded
					/>
				</span>
			{/if}
		{/if}
	</div>
{/snippet}

{#snippet lockedCard()}
	{#if row}
		<!-- svelte-ignore a11y_no_static_element_interactions: the row's own press is the button in it. -->
		<!-- svelte-ignore a11y_click_events_have_key_events -->
		<div class="card row locked" onclick={(event) => pressOnCard(event, () => vaultPrompt.ask())}>
			<EntityLine
				{href}
				name="Hidden"
				glyph="visibility_off"
				{said}
				press={{ called: 'Hidden. Unhide to show this card', run: () => vaultPrompt.ask() }}
			/>
		</div>
	{:else}
		<div class="card locked">
			<Pressable
				class="face"
				feedback="none"
				radius="md"
				aria-label="Hidden. Unhide it to see this card"
				onclick={() => vaultPrompt.ask()}
			>
				<span class="shut"><Withheld /></span>
			</Pressable>
			<div class="body">
				<span class="name withheld">Hidden</span>
				{#if detail}<span class="under"><span class="detail">{detail}</span></span>{/if}
				<div inert><EntityCounts name="Hidden" {cells} /></div>
			</div>
		</div>
	{/if}
{/snippet}

{#if locked}
	{@render lockedCard()}
{:else if menu}
	<ContextMenu triggerClass="card-trigger" label={`Actions for ${name}`} items={menu}>
		{@render card()}
	</ContextMenu>
{:else}
	{@render card()}
{/if}

<style>
	:global(.card-trigger) {
		display: contents;
	}

	.card {
		position: relative;
		display: flex;
		flex-direction: column;
		border-radius: var(--tile-radius);
		background: var(--sift-card);
		border: 1px solid transparent;
		overflow: hidden;
		transition:
			transform var(--dur-fast) var(--ease),
			box-shadow var(--dur-fast) var(--ease);
	}

	.card:not(.locked) {
		cursor: pointer;
	}

	.card:hover {
		transform: translateY(var(--lift-y-sm));
		box-shadow: var(--elev-2);
	}

	.card:active:not(.locked) {
		transform: none;
		box-shadow: none;
	}

	.card.dropping {
		border-color: transparent;
	}

	.card.selected {
		border-color: transparent;
		outline: var(--selected-ring-width) solid var(--sift-accent-ring-line);
		outline-offset: calc(var(--selected-ring-width) * -1);
	}

	.card.row {
		flex-direction: row;
		align-items: center;
		gap: var(--space-3);
		padding-block: var(--space-2);
		border: 0;
		border-block-end: 1px solid var(--sift-line);
		border-radius: 0;
		background: none;
		overflow: visible;
	}

	.card.row:hover {
		transform: none;
		box-shadow: none;
		background: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.card.row:active {
		background: color-mix(in srgb, currentColor var(--layer-pressed), transparent);
	}

	.card.row.selected {
		outline: none;
		background: var(--selected-row);
	}

	.card.selected :global(.face:not(.avatar)) {
		clip-path: inset(
			var(--selected-ring-width) round calc(var(--tile-radius) - var(--selected-ring-width))
		);
	}

	.card.selected .rating-corner {
		visibility: hidden;
	}

	.taking {
		position: absolute;
		inset: 0;
		z-index: 2;
		display: grid;
		place-items: center;
		padding: var(--space-2);
		background: var(--sift-accent-wash);
		pointer-events: none;
	}

	.taking span {
		padding: var(--space-1) var(--space-3);
		border-radius: var(--radius-md);
		background: var(--sift-scrim);
		color: var(--foreground);
		font: var(--text-label);
		text-align: center;
	}

	.card :global(.face:not(.avatar)) {
		position: relative;
		display: block;
		aspect-ratio: 2 / 3;
		overflow: hidden;
		background: var(--sift-surface-3);
		text-decoration: none;
	}

	.card :global(.face:not(.avatar)) > :global(.avatar) {
		position: absolute;
		inset: 0;
		aspect-ratio: auto;
	}

	.sites {
		position: absolute;
		inset-inline: var(--space-2);
		inset-block-end: var(--space-2);
		display: flex;
		flex-wrap: wrap-reverse;
		gap: var(--space-1);
		pointer-events: none;
	}

	.site-mark {
		inline-size: var(--space-5);
		block-size: var(--space-5);
		border-radius: var(--radius-sm);
		object-fit: contain;
	}

	.scrim {
		position: absolute;
		inset: 0;
		background: linear-gradient(to top, rgb(6 7 10 / 0.35), transparent 40%);
		pointer-events: none;
	}

	.scrim.held,
	.card:hover .scrim.holds,
	.card:has(:focus-visible) .scrim.holds {
		background:
			linear-gradient(to bottom, rgb(6 7 10 / 0.35), transparent 25%),
			linear-gradient(to top, rgb(6 7 10 / 0.35), transparent 40%);
	}

	.body {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		padding: var(--space-3);
		min-width: 0;
	}

	.name {
		position: relative;
		display: block;
		max-inline-size: 100%;
		color: var(--sift-ink);
		font: var(--text-body);
		text-decoration: none;
		overflow: hidden;
	}

	.whole {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		overflow: hidden;
		overflow-wrap: anywhere;
	}

	.name:hover {
		text-decoration: underline;
	}

	.name.withheld {
		color: var(--sift-ink-3);
	}

	.name.withheld:hover {
		text-decoration: none;
	}

	.shut {
		position: absolute;
		inset: 0;
	}

	.card.locked:hover {
		transform: none;
		box-shadow: none;
	}

	.detail {
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.network {
		display: inline-flex;
		min-inline-size: 0;
	}

	.under {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-block-size: 18px;
	}

	.pinned {
		display: inline-flex;
		align-items: center;
		color: var(--muted-foreground);
	}

	.creator-mark {
		position: absolute;
		inset-block-end: var(--space-2);
		inset-inline-end: var(--space-2);
		display: inline-flex;
		align-items: center;
	}

	.judge {
		position: absolute;
		inset-block-start: var(--space-2);
		z-index: 1;
		display: inline-flex;
		align-items: center;
		color: var(--foreground);
	}

	.judge {
		opacity: 0;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.judge.set,
	.card:hover .judge,
	.card:has(:focus-visible) .judge {
		opacity: 1;
	}

	@media (hover: none) {
		.judge {
			opacity: 1;
		}
	}

	.heart-corner {
		inset-inline-start: var(--space-2);
	}

	.rating-corner {
		inset-inline-end: var(--space-2);
	}

	.card :global(.face:focus-visible) {
		box-shadow: none;
		outline: none;
	}

	.card :global(.face:focus-visible)::after {
		content: '';
		position: absolute;
		inset: 0;
		z-index: 1;
		border-radius: inherit;
		box-shadow: var(--focus-ring);
		pointer-events: none;
	}

	.name:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	:global(:root[data-motion='reduce']) .card {
		transition: none;
	}

	:global(:root[data-motion='reduce']) .card:hover {
		transform: none;
	}

	:global(:root[data-motion='reduce']) .judge {
		transition: none;
	}
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.name {
			white-space: normal;
		}

		a.name {
			padding-block: calc((var(--touch-target) - 1lh) / 2);
			margin-block: calc((1lh - var(--touch-target)) / 2);
		}
	}
</style>
