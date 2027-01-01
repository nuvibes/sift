<script lang="ts">
	import { keepClear } from '$lib/components/shell/kept-clear.svelte';
	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { coverUrl, wholeCoverUrl } from '$lib/entity/art';
	import { reveal } from '$lib/shell/motion.svelte';
	import {
		COVER_RATIO,
		isCentred,
		sameFrame,
		type CoverMore,
		type Frame
	} from '$lib/entity/cover-frame';
	import CoverFramer from '$lib/components/entity/CoverFramer.svelte';
	import { bandAway } from '$lib/components/entity/band-away.svelte';
	import EntityAbout from '$lib/components/entity/EntityAbout.svelte';
	import EntityCover from '$lib/components/entity/EntityCover.svelte';
	import { faceCoverUrl } from '$lib/people/faces.svelte';
	import { creatorArt } from '$lib/entity/creator-art.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import PictureViewer from '$lib/components/common/PictureViewer.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import RowMenu from '$lib/components/common/RowMenu.svelte';
	import NetworkMark from '$lib/components/entity/NetworkMark.svelte';
	import type { Maker } from '$lib/entity/enrich.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { theBackdrop } from '$lib/components/shell/backdrop';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { withDelete } from '$lib/components/entity/options';
	import type { PickChoice } from '$lib/components/common/verbs';
	import { rememberedFlag } from '$lib/shell/remembered.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { components } from '$lib/api/schema';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		name: string;
		icon?: IconName;
		coverHref?: string;
		coverAssetId?: string | null;
		coverUploadId?: string | null;
		coverAtMs?: number | null;
		coverFrame?: Frame | null;
		creatorName?: string | null;
		siteName?: string | null;
		siteIcon?: string | boolean | null;
		coverTrackId?: string | null;
		art?: string | null;
		counts?: string;
		oCount?: number | null;
		favorite?: boolean;
		rating?: number | null;
		onfavorite?: (favorite: boolean) => void;
		onrate?: (rating: number | null) => void;
		enrichedBy?: readonly { name: string; box: string | null }[];
		madeBy?: Maker | null;
		tags?: components['schemas']['TagOnEntity'][];
		onuntag?: (tagId: string) => void;
		ontag?: (tag: PickChoice) => void | Promise<void>;
		record?: Snippet;
		summary?: Snippet;
		facts?: Snippet;
		mayEdit?: boolean;
		onpicture?: () => void;
		oncover?: (assetId: string | null, atMs: number | null, more?: CoverMore) => Promise<void>;
		underCover?: Snippet;
		editing?: boolean;
		kind?: string;
		glyph?: IconName;
		pmvCreator?: boolean;
		sitesWithin?: number;
		options?: readonly Verb[];
		optionIds?: string[];
		saveForm?: string;
		ondelete?: () => Promise<void>;
		deleteWord?: string;
	}

	let {
		name,
		icon,
		coverAssetId = null,
		coverUploadId = null,
		coverAtMs = null,
		coverFrame = null,
		coverHref,
		creatorName = null,
		siteName = null,
		siteIcon = false,
		coverTrackId = null,
		art = null,
		counts = '',
		oCount = null,
		favorite = false,
		rating = null,
		onfavorite,
		onrate,
		enrichedBy = [],
		madeBy = null,
		tags = [],
		onuntag,
		ontag,
		record,
		summary,
		facts,
		mayEdit = false,
		underCover,
		kind = 'entity',
		pmvCreator = false,
		sitesWithin = 0,
		editing = $bindable(false),
		onpicture,
		oncover,
		options,
		optionIds = [],
		saveForm,
		ondelete,
		deleteWord = 'record',
		glyph = undefined
	}: Props = $props();

	const listed = $derived(
		withDelete(options, Boolean(ondelete && mayEdit && !editing), () => (confirmDelete = true))
	);

	let showingPicture = $state(false);

	const chosenCover = $derived(Boolean(coverAssetId || coverUploadId));

	let confirmRemove = $state(false);
	let removing = $state(false);

	async function removeCover(): Promise<void> {
		if (!oncover || removing) return;
		const was = { assetId: coverAssetId, atMs: coverAtMs, frame: coverFrame };
		const write = oncover;
		removing = true;
		try {
			await write(null, null);
		} catch (error) {
			toasts.show("Sift couldn't remove the cover", { tone: 'error', failure: error });
			return;
		} finally {
			removing = false;
			confirmRemove = false;
		}
		const assetId = was.assetId;
		toasts.show(
			'Cover removed',
			assetId
				? {
						tone: 'success',
						action: {
							label: 'Undo',
							run: () => {
								write(assetId, was.atMs, { frame: was.frame }).catch((error: unknown) =>
									toasts.show("Sift couldn't restore the cover", { tone: 'error', failure: error })
								);
							}
						}
					}
				: { tone: 'success' }
		);
	}

	function askToRemoveCover(): void {
		if (coverUploadId) confirmRemove = true;
		else void removeCover();
	}

	let reframing = $state(false);
	let framing = $state<Frame | null>(null);
	let framingAspect = $state<number | null>(null);
	let savingFrame = $state(false);
	const wholePicture = $derived(
		coverHref && (coverUploadId || coverAssetId)
			? wholeCoverUrl(
					coverHref,
					art,
					coverUploadId ? { uploadId: coverUploadId } : { assetId: coverAssetId, atMs: coverAtMs }
				)
			: null
	);

	function openReframe(): void {
		framing = coverFrame;
		framingAspect = null;
		reframing = true;
	}

	async function saveFrame(): Promise<void> {
		if (!oncover || savingFrame || !framing) return;
		const aspect = framingAspect;
		const frame = aspect && isCentred(framing, aspect, COVER_RATIO) ? null : framing;
		if (sameFrame(frame, coverFrame)) {
			reframing = false;
			return;
		}
		savingFrame = true;
		try {
			if (coverUploadId) await oncover(null, null, { uploadId: coverUploadId, frame });
			else await oncover(coverAssetId, coverAtMs, { frame });
			reframing = false;
		} catch (error) {
			toasts.show("Sift couldn't reframe the cover", { tone: 'error', failure: error });
		} finally {
			savingFrame = false;
		}
	}

	let confirmDelete = $state(false);
	let deleting = $state(false);

	async function reallyDelete(): Promise<void> {
		if (!ondelete || deleting) return;
		deleting = true;
		try {
			await ondelete();
			confirmDelete = false;
		} finally {
			deleting = false;
		}
	}

	const band = $derived(rememberedFlag(`sift.record.${kind}`, false));

	const shut = $derived(bandAway(kind));

	const brief = $derived(phoneWidth.yes && shut.on && !editing);
	const away = $derived(phoneWidth.yes ? brief : shut.on);

	const doors = $derived<Verb[]>(
		phoneWidth.yes && !editing
			? [
					...(record && mayEdit
						? [{ id: 'edit', label: 'Edit', icon: 'edit' as const, run: () => (editing = true) }]
						: []),
					...listed,
					{
						id: 'details',
						label: shut.on ? 'Show the details' : 'Hide the details',
						icon: shut.on ? 'close_fullscreen' : 'open_in_full',
						run: () => (shut.on = !shut.on)
					}
				]
			: listed
	);

	let bandHasOpened = $state(false);
	$effect(() => {
		if (!away) bandHasOpened = true;
	});

	const picture = $derived(
		coverUploadId && coverHref
			? coverUrl(coverHref, art, { uploadId: coverUploadId, frame: coverFrame })
			: coverAssetId && coverTrackId
				? faceCoverUrl(coverTrackId, art)
				: coverAssetId
					? coverHref
						? coverUrl(coverHref, art, {
								assetId: coverAssetId,
								atMs: coverAtMs,
								frame: coverFrame
							})
						: `/api/assets/${encodeURIComponent(coverAssetId)}/thumb`
					: creatorName && creatorArt.has(creatorName)
						? `/api/creator-art/${encodeURIComponent(creatorName)}`
						: siteIcon && coverHref
							? coverUrl(coverHref, art, {
									icon: typeof siteIcon === 'string' ? siteIcon : null
								})
							: null
	);

	const insteadOf = $derived(
		coverAssetId && !coverTrackId ? `/api/assets/${encodeURIComponent(coverAssetId)}/thumb` : null
	);

	const pictureIsAMark = $derived(
		!coverUploadId &&
			!coverAssetId &&
			!(creatorName && creatorArt.has(creatorName)) &&
			Boolean(siteIcon)
	);

	const backdrop = theBackdrop();
	$effect(() => {
		backdrop.stand(picture);
		return () => backdrop.stand(null);
	});
</script>

{#snippet pageControls()}
	{#if record && mayEdit && (editing || !phoneWidth.yes)}
		{#if editing}
			<Button onclick={() => (editing = false)}>Cancel</Button>
			{#if saveForm}
				<Button type="submit" form={saveForm} icon="save" tone="primary">Save</Button>
			{/if}
		{:else}
			<Button icon="edit" onclick={() => (editing = true)}>Edit</Button>
		{/if}
	{/if}
	{#if doors.length > 0}
		<RowMenu
			verbs={doors}
			ids={optionIds}
			label={phoneWidth.yes ? 'Options' : `Options for ${name}`}
			words={phoneWidth.yes ? undefined : 'Options'}
		/>
	{/if}

	{#if !editing && !phoneWidth.yes}
		<Tooltip label={shut.on ? 'Show the details' : 'Hide the details'}>
			<Button
				icon={shut.on ? 'close_fullscreen' : 'open_in_full'}
				pressed={shut.on}
				onclick={() => (shut.on = !shut.on)}
				aria-label={shut.on ? 'Show the details' : 'Hide the details'}
			/>
		</Tooltip>
	{/if}
{/snippet}

{#snippet disclosure()}
	<Button
		icon={band.on ? 'expand_less' : 'expand_more'}
		tone="ghost"
		onclick={() => (band.on = !band.on)}
		aria-expanded={band.on}
	>
		{band.on ? 'Show less' : 'Show more'}
	</Button>
{/snippet}

{#snippet besideName()}
	{#if sitesWithin > 0}
		<span class="network-mark"><NetworkMark count={sitesWithin} /></span>
	{/if}
	{#if pmvCreator}
		<Tooltip label="PMV creator" placement="top">
			<span class="verified"><Icon name="cinematic_blur" size={20} label="PMV creator" /></span>
		</Tooltip>
	{/if}
	{#if record && !brief}{@render disclosure()}{/if}
{/snippet}

{#snippet about()}
	<EntityAbout
		{name}
		{summary}
		{counts}
		{oCount}
		{favorite}
		{rating}
		{onfavorite}
		{onrate}
		{enrichedBy}
		{madeBy}
		{tags}
		{onuntag}
		{ontag}
		{editing}
		{brief}
	/>
{/snippet}

<div class="top" class:brief class:dots={phoneWidth.yes && !editing}>
	{#if brief}
		<div class="picture">
			<EntityCover
				{name}
				{picture}
				{insteadOf}
				mark={pictureIsAMark}
				{glyph}
				editing={false}
				mayEdit={false}
				removing={false}
				small
				onenlarge={() => (showingPicture = true)}
			/>
		</div>
	{/if}
	<div class="title-row" {@attach keepClear}>
		<PageHeader
			icon={brief ? undefined : icon}
			title={name}
			beside={(record && !brief) || pmvCreator || sitesWithin > 0 ? besideName : undefined}
			controls={pageControls}
		/>
	</div>

	{#if brief}
		{@render about()}
	{:else}
		<div class="band" class:open={!away} aria-hidden={away}>
			<div class="held">
				<header class="hero">
					<div class="cover-column">
						<EntityCover
							{name}
							{picture}
							{insteadOf}
							mark={pictureIsAMark}
							{glyph}
							{editing}
							{mayEdit}
							{onpicture}
							onremove={mayEdit && oncover && chosenCover ? askToRemoveCover : undefined}
							onreframe={mayEdit && oncover && chosenCover && wholePicture
								? openReframe
								: undefined}
							{removing}
							onenlarge={() => (showingPicture = true)}
						/>
						{#if bandHasOpened}
							{@render underCover?.()}
						{/if}
					</div>

					{@render about()}

					{#if facts || (record && band.on)}
						<div class="facts">
							<Scroller>
								<div class="stack">
									{@render facts?.()}
									{#if record && band.on}
										<div class="record-fold" transition:reveal|local={{ pace: 'base' }}>
											{@render record()}
										</div>
									{/if}
								</div>
							</Scroller>
						</div>
					{/if}
				</header>
			</div>
		</div>
	{/if}
</div>

{#if picture}
	<PictureViewer bind:open={showingPicture} src={picture} {name} />
{/if}

{#if oncover}
	<ConfirmDialog
		bind:open={confirmRemove}
		title="Delete this cover?"
		consequence="You uploaded this picture, so deleting the cover also permanently deletes it. The {deleteWord} uses the default cover instead."
		confirmLabel="Delete"
		destructive
		confirmDisabled={removing}
		onconfirm={() => void removeCover()}
	/>
{/if}

{#if oncover && wholePicture}
	<ConfirmDialog
		bind:open={reframing}
		title="Reframe the cover"
		consequence="Drag the frame to choose the part of the picture to show. Drag a corner to zoom."
		confirmLabel="Save"
		destructive={false}
		confirmDisabled={savingFrame || !framing}
		onconfirm={() => void saveFrame()}
	>
		{#snippet extra()}
			{#if reframing}
				{#key wholePicture}
					<CoverFramer
						src={wholePicture}
						bind:frame={framing}
						ratio={COVER_RATIO}
						onmeasured={(aspect) => (framingAspect = aspect)}
					/>
				{/key}
			{/if}
		{/snippet}
	</ConfirmDialog>
{/if}

{#if ondelete}
	<ConfirmDialog
		bind:open={confirmDelete}
		title="Delete {name}?"
		consequence="This deletes the {deleteWord} and all of its details. It doesn't delete your files."
		more="This removes the {deleteWord} from your files but doesn't delete them."
		confirmLabel="Delete"
		destructive
		confirmDisabled={deleting}
		onconfirm={() => void reallyDelete()}
	/>
{/if}

<style>
	.verified {
		display: inline-flex;
		align-items: center;
	}

	.network-mark {
		display: inline-flex;
		align-items: center;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.top {
		position: relative;
	}

	.title-row {
		position: relative;
	}

	.hero {
		display: grid;
		grid-template-columns: var(--entity-cover-width) minmax(14rem, 24rem) minmax(0, 1fr);
		grid-template-rows: auto minmax(0, 1fr);
		grid-template-areas:
			'cover about .'
			'cover about facts';
		gap: var(--space-4) var(--space-6);
		padding-block-start: var(--space-3);
	}

	.cover-column {
		align-self: start;
	}

	.cover-column {
		grid-area: cover;
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	.band {
		display: grid;
		grid-template-rows: 0fr;
		transition: grid-template-rows var(--dur-base) var(--ease);
		position: relative;
	}

	.band.open {
		grid-template-rows: 1fr;
	}

	.held {
		overflow: hidden;
		min-block-size: 0;
	}

	.band[aria-hidden='true'] .held {
		visibility: hidden;
		transition: visibility var(--dur-base) linear;
	}

	.band.open .held {
		visibility: visible;
		transition: none;
	}

	.facts {
		grid-area: facts;
		min-block-size: 0;
		min-inline-size: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.record-fold {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.hero {
			grid-template-columns: var(--entity-cover-width) minmax(0, 1fr);
			grid-template-rows: auto;
			grid-template-areas:
				'cover about'
				'facts facts';
			gap: var(--space-4);
		}

		.dots .title-row :global(.page-header .controls) {
			flex: none;
			margin-inline-start: auto;
		}

		.top.brief {
			display: grid;
			grid-template-columns: 68px minmax(0, 1fr);
			grid-template-areas:
				'picture title'
				'picture about';
			align-items: start;
			column-gap: var(--space-3);
		}

		.picture {
			grid-area: picture;
		}

		.brief .title-row {
			grid-area: title;
			min-inline-size: 0;
		}

		.brief .title-row :global(.page-header > .row) {
			flex-wrap: nowrap;
		}

		.brief .title-row :global(h1) {
			min-inline-size: 0;
			overflow-wrap: anywhere;
		}
	}
</style>
