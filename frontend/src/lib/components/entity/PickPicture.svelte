<script lang="ts">
	/* LIVE: nothing moves it (the pictures to choose from, read each time the sheet opens and dropped when it closes) */
	import { faultOr } from '$lib/api/fault';
	import Button from '$lib/components/common/Button.svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Slider from '$lib/components/common/Slider.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { spriteUrl, thumbUrl } from '$lib/entity/art';
	import { COVER_RATIO, isCentred, type Frame } from '$lib/entity/cover-frame';
	import CoverFramer from '$lib/components/entity/CoverFramer.svelte';
	import { frameAt, frameBox, usable, type SpriteSheet } from '$lib/player/trickplay';
	import { clock } from '$lib/edit/edit.svelte';
	import type { components } from '$lib/api/schema';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		name: string;
		query: Record<string, unknown>;
		current?: string | null;
		onpick: (assetId: string, atMs: number | null, frame: Frame | null) => Promise<void>;
		onupload?: (file: File) => Promise<void>;
	}

	let { open = $bindable(false), name, query, current = null, onpick, onupload }: Props = $props();

	const HOW_MANY = 60;

	type Row = Pick<components['schemas']['AssetSummary'], 'id' | 'media_type' | 'duration_ms'>;

	type Framing = { id: string; durationMs: number; sheet: SpriteSheet | null; art?: string | null };

	let items = $state<Row[]>([]);
	let loading = $state(false);
	let problem = $state<string | undefined>();
	let saving = $state('');

	let framing = $state<Framing | null>(null);

	type Fitting = {
		id: string;
		atMs: number | null;
		src?: string;
		tile?: { sheet: SpriteSheet; art?: string | null; index: number; aspect: number };
	};
	let fitting = $state<Fitting | null>(null);
	let fitFrame = $state<Frame | null>(null);
	let fitAspect = $state<number | null>(null);

	function fit(next: Fitting) {
		fitFrame = null;
		fitAspect = next.tile?.aspect ?? null;
		fitting = next;
	}

	function chosenFrame(): Frame | null {
		if (!fitFrame || !fitAspect) return null;
		return isCentred(fitFrame, fitAspect, COVER_RATIO) ? null : fitFrame;
	}
	let atMs = $state(0);
	let moved = $state(false);

	const FRAME_WIDTH = 320;
	let sheetSize = $state({ width: 0, height: 0 });
	const box = $derived.by(() => {
		const sheet = framing?.sheet;
		if (!sheet || sheetSize.width === 0) return null;
		const seconds = atMs / 1000;
		const duration = (framing?.durationMs ?? 0) / 1000;
		return frameBox(sheet, frameAt(sheet, seconds, duration), FRAME_WIDTH, sheetSize);
	});

	function measure(event: Event) {
		const image = event.currentTarget as HTMLImageElement;
		sheetSize = { width: image.naturalWidth, height: image.naturalHeight };
	}

	let closings = 0;
	let readings = 0;

	$effect(() => {
		if (!open) {
			closings += 1;
			framing = null;
			fitting = null;
		}
	});

	$effect(() => {
		if (open) void load();
	});

	async function load() {
		const mine = ++readings;
		loading = true;
		problem = undefined;
		try {
			const answer = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
				query: { ...query, limit: HOW_MANY, sort: 'newest', counted: 'false' }
			});
			if (mine !== readings) return;
			items = (answer.items ?? []).filter((one) => one?.id);
		} catch (error) {
			if (mine !== readings) return;
			problem = faultOr(error, "Sift couldn't load the files to choose from.");
			items = [];
		} finally {
			if (mine === readings) loading = false;
		}
	}

	async function press(one: Row) {
		if (saving || framing) return;
		if (one.media_type !== 'video' || !one.duration_ms) {
			fit({ id: one.id, atMs: null, src: `/api/assets/${encodeURIComponent(one.id)}/thumb` });
			return;
		}
		const mine = closings;
		saving = one.id;
		problem = undefined;
		try {
			const detail = await api.get<components['schemas']['AssetDetail']>(
				`/assets/${encodeURIComponent(one.id)}`
			);
			if (mine !== closings) return;
			framing = {
				id: one.id,
				durationMs: one.duration_ms,
				sheet: usable(detail.sprite) ? detail.sprite : null,
				art: detail.art
			};
			atMs = 0;
			moved = false;
		} catch (error) {
			if (mine === closings) problem = faultOr(error, "Sift couldn't open that video.");
		} finally {
			saving = '';
		}
	}

	async function upload(file: File) {
		if (saving || !onupload) return;
		saving = 'upload';
		problem = undefined;
		try {
			await onupload(file);
			open = false;
			framing = null;
		} catch (error) {
			problem =
				error instanceof ApiError && error.detail
					? error.detail
					: "Sift couldn't use that picture.";
		} finally {
			saving = '';
		}
	}

	function fitClip(clip: Framing, moment: number | null) {
		if (moment === null || !clip.sheet || sheetSize.width === 0) {
			fit({ id: clip.id, atMs: moment, src: thumbUrl({ id: clip.id, art: clip.art }) });
			return;
		}
		const tileWidth = sheetSize.width / clip.sheet.columns;
		const tileHeight = sheetSize.height / clip.sheet.rows;
		fit({
			id: clip.id,
			atMs: moment,
			tile: {
				sheet: clip.sheet,
				art: clip.art,
				index: frameAt(clip.sheet, moment / 1000, clip.durationMs / 1000),
				aspect: tileWidth / tileHeight
			}
		});
	}

	async function choose(assetId: string, moment: number | null, frame: Frame | null = null) {
		if (saving) return;
		saving = assetId;
		problem = undefined;
		try {
			await onpick(assetId, moment, frame);
			open = false;
			framing = null;
			fitting = null;
		} catch (error) {
			if (error instanceof ApiError && error.status === 404) {
				problem = "That file isn't in your library anymore.";
				items = items.filter((one) => one.id !== assetId);
				framing = null;
				fitting = null;
			} else {
				problem = faultOr(error, "Sift couldn't use that file as the picture.");
			}
		} finally {
			saving = '';
		}
	}
</script>

<Modal
	bind:open
	title="The picture for {name}"
	description="Choose a file to use as the picture for {name}. The current one is marked."
	onback={fitting ? () => (fitting = null) : framing ? () => (framing = null) : undefined}
>
	{#snippet children()}
		<Problem message={problem} />
		{#if fitting}
			{@const chosen = fitting}
			{#key `${chosen.id}:${chosen.atMs}`}
				{#if chosen.tile}
					{@const tile = chosen.tile}
					<CoverFramer bind:frame={fitFrame} aspect={tile.aspect} ratio={COVER_RATIO}>
						{#snippet picture(size)}
							{@const cell = frameBox(tile.sheet, tile.index, size.width, sheetSize)}
							<figure
								class="tile"
								style:width="{cell.width}px"
								style:height="{cell.height}px"
								style:background-image="url({spriteUrl({ id: chosen.id, art: tile.art })})"
								style:background-size={cell.backgroundSize}
								style:background-position={cell.backgroundPosition}
							></figure>
						{/snippet}
					</CoverFramer>
				{:else}
					<CoverFramer
						bind:frame={fitFrame}
						src={chosen.src}
						ratio={COVER_RATIO}
						onmeasured={(aspect) => (fitAspect = aspect)}
					/>
				{/if}
			{/key}
		{:else if framing}
			<div class="moment">
				{#if framing.sheet}
					<img
						class="strip"
						src={spriteUrl({ id: framing.id, art: framing.art })}
						alt=""
						aria-hidden="true"
						onload={measure}
					/>
				{/if}

				{#if !moved}
					<img class="still" src={thumbUrl({ id: framing.id, art: framing.art })} alt="" />
				{:else if box}
					<figure
						class="frame"
						style:width="{box.width}px"
						style:height="{box.height}px"
						style:background-image="url({spriteUrl({ id: framing.id, art: framing.art })})"
						style:background-size={box.backgroundSize}
						style:background-position={box.backgroundPosition}
					></figure>
				{:else}
					<p class="quiet">
						Sift hasn't created preview frames for this video yet. You can still choose a frame by
						its time.
					</p>
				{/if}

				<Slider
					min={0}
					max={framing.durationMs}
					step={100}
					value={atMs}
					label="Which frame of the video"
					valueText={clock(atMs)}
					oninput={(next) => {
						atMs = next;
						moved = true;
					}}
				/>
				<p class="at">{clock(atMs)} of {clock(framing.durationMs)}</p>
			</div>
		{:else if loading}
			<Empty scope="block" busy>Loading your files.</Empty>
		{:else if items.length === 0}
			<Empty scope="block">There aren't any files to choose from yet.</Empty>
		{:else}
			<ul class="grid">
				{#each items as one (one.id)}
					<li>
						<Hint
							onlyWhy
							heading="This is the picture"
							sentence={one.id === current ? GREYED.chosenPicture : ''}
							stretch
						>
							<Pressable
								feedback="lift"
								radius="md"
								class="frame"
								picked={one.id === current}
								disabled={one.id === current || saving === one.id}
								onclick={() => void press(one)}
								aria-label={one.id === current ? 'This is the picture' : 'Use this as the picture'}
							>
								<span class="shot">
									<img src="/api/assets/{encodeURIComponent(one.id)}/thumb" alt="" loading="lazy" />
								</span>
							</Pressable>
						</Hint>
					</li>
				{/each}
			</ul>
		{/if}
	{/snippet}

	{#snippet footer()}
		<div class="buttons">
			{#if fitting}
				{@const chosen = fitting}
				<Button type="button" onclick={() => (fitting = null)}>Back</Button>
				<Button
					type="button"
					tone="primary"
					disabled={momentary(saving !== '')}
					onclick={() => void choose(chosen.id, chosen.atMs, chosenFrame())}
				>
					Choose this picture
				</Button>
			{:else if framing}
				{@const clip = framing}
				<Button type="button" onclick={() => (framing = null)}>Back</Button>
				<Button type="button" onclick={() => fitClip(clip, null)}>
					Choose the file's own picture
				</Button>

				<Button
					type="button"
					tone="primary"
					disabled={momentary(saving !== '')}
					onclick={() => fitClip(clip, moved ? atMs : null)}
				>
					Choose this frame
				</Button>
			{:else}
				{#if onupload}
					<ChooseFile
						accept="image/*"
						icon="upload"
						disabled={momentary(saving !== '')}
						busy={saving === 'upload'}
						label="Choose a picture for {name}"
						onchoose={(file) => void upload(file)}
					>
						Upload a picture
					</ChooseFile>
				{/if}
				<Button type="button" onclick={() => (open = false)}>Close</Button>
			{/if}
		</div>
	{/snippet}
</Modal>

<style>
	.moment {
		display: grid;
		justify-items: center;
		gap: var(--space-3);
	}

	.strip {
		position: absolute;
		inline-size: 0;
		block-size: 0;
		opacity: 0;
		pointer-events: none;
	}

	.still {
		inline-size: 320px;
		max-inline-size: 100%;
		block-size: auto;
		border-radius: var(--radius-md);
	}

	.tile {
		margin: 0;
		background-repeat: no-repeat;
	}

	.frame {
		margin: 0;
		overflow: hidden;
		border-radius: var(--radius-lg);
		background-color: var(--sift-bg);
		background-repeat: no-repeat;
		box-shadow: var(--elev-2);
	}

	.at {
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(6rem, 1fr));
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.grid :global(.frame) {
		inline-size: 100%;
		padding: 0;
		overflow: hidden;
	}

	.shot {
		display: block;
		inline-size: 100%;
		aspect-ratio: 3 / 4;
		border-radius: var(--radius-md);
		overflow: hidden;
		background: var(--sift-surface-3);
	}

	.shot img {
		inline-size: 100%;
		block-size: 100%;
		object-fit: cover;
	}
</style>
