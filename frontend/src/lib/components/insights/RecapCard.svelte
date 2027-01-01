<script lang="ts" module>
	import type { RecapCard as Card } from '$lib/library/recaps.svelte';

	export function savable(card: Card): boolean {
		return !card.hidden && card.hidden_things.length === 0 && card.statement.length > 0;
	}
</script>

<script lang="ts">
	import { untrack } from 'svelte';

	import Icon from '$lib/components/Icon.svelte';
	import FigureCard from '$lib/components/charts/FigureCard.svelte';
	import RankedList from '$lib/components/charts/RankedList.svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import type { components } from '$lib/api/schema';
	import { figureWords, saidOf, timeWords, wordsOf } from '$lib/components/insights/figures';
	import { KIND_WORDS } from '$lib/components/insights/words';
	import Days from '$lib/components/insights/cards/Days.svelte';
	import { DAYS_MOST, designOf, type Design } from '$lib/components/insights/cards/design';
	import Ground from '$lib/components/insights/cards/Ground.svelte';
	import Podium from '$lib/components/insights/cards/Podium.svelte';
	import Shares from '$lib/components/insights/cards/Shares.svelte';
	import Skyline from '$lib/components/insights/cards/Skyline.svelte';
	import Tally from '$lib/components/insights/cards/Tally.svelte';
	import Wall, { type WallShape } from '$lib/components/insights/cards/Wall.svelte';
	import BeforeAfter from '$lib/components/insights/cards/year/BeforeAfter.svelte';
	import Closing from '$lib/components/insights/cards/year/Closing.svelte';
	import FirstLast from '$lib/components/insights/cards/year/FirstLast.svelte';
	import Heat from '$lib/components/insights/cards/year/Heatmap.svelte';
	import Mosaic from '$lib/components/insights/cards/year/Mosaic.svelte';
	import Race from '$lib/components/insights/cards/year/Race.svelte';
	import SessionSteps from '$lib/components/insights/cards/year/SessionPath.svelte';
	import { familyOf, groundOf, swatchOf, type Family } from '$lib/components/insights/cards/family';
	import type { SessionPath } from '$lib/components/insights/cards/kinds';
	import type { RecapCard } from '$lib/library/recaps.svelte';
	import { keyWords } from '$lib/components/insights/cards/voice';
	import { shedToFit } from '$lib/components/insights/cards/whole';
	import { arrive, motion } from '$lib/shell/motion.svelte';

	type NamedRow = components['schemas']['NamedRow'];
	type HistoryPiece = components['schemas']['HistoryPiece'];
	type Designed = RecapCard;
	export type Shape = '1x1' | '2x1' | '2x2' | '4x2' | '6x2';

	interface Props {
		card: RecapCard;
		heading?: string;
		place?: string;
		foot?: string;
		size?: 'micro' | 'story' | 'hero' | 'tile';
		shape?: Shape;
		session?: SessionPath | null;
		ground?: readonly string[] | null;
		family?: Family;
		accent?: number | null;
		build?: boolean;
	}

	let {
		card,
		heading = '',
		place = '',
		foot = '',
		size = 'story',
		shape = '2x2',
		session = null,
		ground = null,
		family,
		accent,
		build = true
	}: Props = $props();

	const designed = $derived(card as Designed);
	const kin = $derived(family ?? familyOf(card.kind));
	const swatch = $derived(swatchOf(kin, accent ?? designed.accent_hue));
	const roomy = $derived(size !== 'micro' && !(size === 'tile' && shape === '1x1'));
	const BANDED: readonly string[] = ['picture', 'podium', 'marks'];
	const LEAST: readonly string[] = ['.said', '.context', '.tally'];

	const own = $derived.by(() => {
		if (!roomy) return null;
		const { kind } = card;
		if (kind === 'mosaic' && card.rows.length > 0) return kind;
		if (kind === 'first_last' && card.rows.length > 0) return kind;
		if ((kind === 'before_after' || kind === 'race') && card.chart) return kind;
		if (kind === 'heatmap' && card.calendar && card.calendar.days.length > DAYS_MOST) return kind;
		if (kind === 'closing' && card.figures.length > 0) return kind;
		if (kind === 'session' && session && session.steps.length > 0) return kind;
		return null;
	});

	const rows = $derived(
		(card.rows ?? []).map((row) => ({ ...row, said: saidOf(row.said, row.value, row.unit) }))
	);
	const covered = $derived(rows.some((row) => row.cover));

	const mark = $derived(
		card.kind === 'top_site' || card.statement.find((piece) => piece.kind !== null)?.kind === 'site'
	);
	const square = $derived(card.kind === 'top_song');

	const design = $derived<Design | null>(
		roomy ? (own ? 'own' : designOf(card, mark, square)) : null
	);

	const towers = $derived(
		(card.chart?.bars ?? []).map((bar) => ({
			when:
				card.chart?.bars.length === 24 && /^\d{2}$/.test(bar.label)
					? timeWords(Number(bar.label) * 60)
					: bar.label,
			value: bar.parts.reduce((sum, part) => sum + part.value, 0)
		}))
	);
	const barWords = $derived(
		wordsOf(
			(card.chart?.bars ?? []).map((bar) => ({
				value: bar.parts.reduce((sum, part) => sum + part.value, 0),
				said: bar.said
			})),
			card.chart?.unit ?? 'ms'
		)
	);
	const partWords = $derived(wordsOf(card.chart?.bars[0]?.parts ?? [], card.chart?.unit ?? 'ms'));

	const pictures = $derived(card.hidden || size === 'micro' ? [] : (ground ?? groundOf([card])));

	const headline = $derived(designed.headline ?? null);
	const context = $derived(designed.context ?? null);
	const voiced = $derived(Boolean(context && context.length > 0));
	const mute = $derived(
		!card.figure &&
			!(headline && headline.length > 0) &&
			card.statement.length === 0 &&
			card.figures.length === 0 &&
			card.hidden_things.length === 0
	);

	const LONG = 90;
	const long = $derived(card.statement.reduce((sum, piece) => sum + piece.text.length, 0) > LONG);
	const subject = $derived(
		card.statement.find((piece) => piece.kind !== null)?.text ?? card.figure?.label ?? ''
	);
	const figureSaid = $derived(
		card.figure ? saidOf(card.figure.said, card.figure.value, card.figure.unit) : ''
	);
	const reach = $derived(figureSaid.length > 8 ? 'far' : figureSaid.length > 5 ? 'wide' : '');

	const BEAT_MS = 450;
	let beat = $state(untrack(() => (build && size !== 'micro' && !motion.reduced ? 1 : 2)));
	$effect(() => {
		if (beat !== 1) return;
		const wait = setTimeout(() => (beat = 2), BEAT_MS);
		return () => clearTimeout(wait);
	});
</script>

{#snippet name(row: NamedRow)}
	<HistorySentence pieces={[row.piece]} />
{/snippet}

{#snippet portrait(row: NamedRow)}
	{#if row.cover !== null}
		<Avatar src={row.cover} name={row.piece.text} decorative lazy />
	{/if}
{/snippet}

{#snippet line(said: HistoryPiece[])}
	{#each said as one, at (at)}{#if one.kind === null && !one.href && one.rest.length === 0}{#each keyWords(one.text) as part, index (index)}{#if part.key}<strong>
						{part.text}
					</strong>{:else}{part.text}{/if}{/each}{:else}<HistorySentence
				pieces={[one]}
			/>{/if}{/each}
{/snippet}

{#snippet picture()}
	{#if own === 'mosaic'}
		<Mosaic {rows} />
	{:else if own === 'first_last'}
		<FirstLast {rows} figure={card.figure} />
	{:else if own === 'before_after' && card.chart}
		<BeforeAfter chart={card.chart} {rows} />
	{:else if own === 'race' && card.chart}
		<Race {rows} chart={card.chart} />
	{:else if own === 'heatmap' && card.calendar}
		<Heat calendar={card.calendar} label={heading || KIND_WORDS.all} />
	{:else if own === 'closing'}
		<Closing figures={card.figures} cover={card.cover} />
	{:else if own === 'session' && session}
		<SessionSteps path={session} />
	{:else if design === 'wall' && designed.wall}
		<div class="picture"><Wall wall={designed.wall} {rows} /></div>
	{:else if design === 'podium'}
		<Podium {rows} />
	{:else if design === 'marks'}
		<Podium {rows} marks />
	{:else if design === 'days' && card.calendar}
		<Days
			days={card.calendar.days}
			format={wordsOf(card.calendar.days, card.calendar.unit)}
			label={heading || KIND_WORDS.all}
		/>
	{:else if design === 'skyline'}
		<Skyline bars={towers} format={barWords} label={KIND_WORDS.all} />
	{:else if design === 'shares' && card.chart}
		<Shares parts={card.chart.bars[0].parts} format={partWords} />
	{:else if design === 'calendar' && card.calendar}
		<Heat calendar={card.calendar} label={heading || KIND_WORDS.all} />
	{:else if design === 'list'}
		<RankedList {rows} {name} cover={covered ? portrait : undefined} most={5} lead={covered} />
	{:else if card.cover}
		<div class="picture is-{design}">
			<div class="fit framed">
				<Avatar
					src={card.cover}
					name={subject}
					shape={design === 'picture' ? 'portrait' : 'face'}
					mark={design === 'mark'}
					bare={design === 'mark'}
					decorative
				/>
			</div>
		</div>
	{/if}
{/snippet}

<article
	class="recap-card {size}"
	class:hidden-card={card.hidden}
	data-card={card.kind}
	data-family={kin}
	data-swatch={swatch}
	style:--family-hue="var(--family-{kin}-{swatch})"
	data-shape={size === 'tile' ? shape : undefined}
	data-design={design}
	data-built={beat === 2}
	data-savable={savable(card)}
>
	{#if pictures.length > 0}
		<Ground {pictures} />
	{/if}
	<div class="inside">
		{#if (size === 'story' || size === 'hero') && (heading || place)}
			<header class="head">
				<span>{heading}</span>
				<span class="place">{place}</span>
			</header>
		{:else if size === 'tile' && shape !== '1x1' && heading}
			<header class="head"><span>{heading}</span></header>
		{/if}
		{#if card.hidden}
			<div class="locked">
				<Icon name="visibility_off" size={34} filled label="Hidden" />
			</div>
		{:else}
			<div class="card" class:pictured={design !== null}>
				{#if design !== null}
					<div class="art">{@render picture()}</div>
				{/if}
				<div
					class="words"
					class:quiet={!card.figure && !(headline && headline.length > 0)}
					class:mute
					use:shedToFit={size === 'tile' && !BANDED.includes(design ?? '') ? LEAST : []}
				>
					{#if headline && headline.length > 0 && size !== 'micro'}
						<p class="headline">{@render line(headline)}</p>
					{/if}
					{#key beat}
						<div class="later" class:waiting={beat === 1} in:arrive={{ y: 12, pace: 'slow' }}>
							{#if card.figure && own !== 'first_last'}
								<div
									class="number {size === 'micro' ? '' : reach}"
									class:clock={card.figure.unit === 'minute_of_day'}
								>
									<FigureCard
										label={card.figure.label}
										value={card.figure.value}
										format={(value) =>
											value === card.figure?.value
												? figureSaid
												: figureWords(value, card.figure?.unit ?? 'count')}
										counts={beat === 2 && card.figure.unit !== 'minute_of_day'}
										size={size === 'micro' ? 'small' : 'hero'}
										tone="lit"
										ground={false}
									/>
								</div>
							{/if}
							{#if voiced && context}
								<p class="context">{@render line(context)}</p>
							{/if}
							<p
								class="said"
								class:defines={voiced}
								class:captioned={card.figure !== null && card.figure !== undefined}
								class:long
							>
								<HistorySentence pieces={card.statement} />
							</p>
							{#if roomy && card.figures.length > 0 && own !== 'closing'}
								<Tally figures={card.figures} />
							{/if}
						</div>
					{/key}
					{#if card.hidden_things.length > 0}
						<p class="mark">
							<Icon name="visibility_off" size={16} filled />
							This card names something you hid
						</p>
					{/if}
				</div>
			</div>
		{/if}
		{#if foot && (size === 'story' || size === 'hero')}
			<footer class="foot">
				<span>{foot}</span>
				<span class="brand">Sift</span>
			</footer>
		{/if}
	</div>
</article>

<style>
	.recap-card {
		--sift-accent-shade-1: color-mix(in oklch, var(--family-hue) 46%, black);
		--sift-accent-shade-2: color-mix(in oklch, var(--family-hue) 24%, black);
		--sift-accent-tint-1: color-mix(in oklch, var(--family-hue) 42%, white);
		--sift-accent-tint-2: color-mix(in oklch, var(--family-hue) 18%, white);
		--card-face: var(--story-face);
		--card-face-small: var(--story-face-small);
		position: relative;
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		isolation: isolate;
		overflow: hidden;
		outline: 1px solid var(--sift-line);
		outline-offset: -1px;
		border-radius: var(--radius-lg);
		background-image:
			radial-gradient(120% 60% at 20% 0%, var(--sift-accent-shade-1), transparent 70%),
			linear-gradient(180deg, var(--sift-accent-shade-1), var(--sift-accent-shade-2));
		box-shadow: var(--elev-3);
		color: var(--sift-ink);
	}

	.story {
		container-type: inline-size;
		contain: size;
		inline-size: 100%;
		aspect-ratio: 9 / 16;
	}

	.hero {
		container-type: inline-size;
		inline-size: min(100%, calc(var(--story-width) * 3));
		contain: size;
		aspect-ratio: 9 / 16;
		margin-inline: auto;
	}

	.tile {
		--card-face: var(--tile-face);
		--card-face-small: var(--tile-face-small);
		container: tile / var(--tile-by, size);
		grid-template-columns: minmax(0, 1fr);
		inline-size: 100%;
		block-size: var(--tile-high, 100%);
	}

	.story > .inside,
	.hero > .inside {
		--space-1: var(--story-space-1);
		--space-2: var(--story-space-2);
		--space-3: var(--story-space-3);
		--space-4: var(--story-space-4);
		--space-5: var(--story-space-5);
		--space-6: var(--story-space-6);
		--space-8: var(--story-space-8);
		--space-10: var(--story-space-10);
		--radius-sm: var(--story-radius-sm);
		--radius-md: var(--story-radius-md);
		--text-figure: var(--story-text-figure);
		--text-display: var(--story-text-display);
		--text-h2: var(--story-text-h2);
		--text-h3: var(--story-text-h3);
		--text-body-sm: var(--story-text-body-sm);
		--text-label: var(--story-text-label);
		--text-micro: var(--story-text-micro);
		--list-cover: var(--story-list-cover);
		--lead-cover: var(--story-lead-cover);
		--chart-mark-gap: var(--story-chart-mark-gap);
		--page-measure: var(--story-page-measure);
		--ranked-row: auto;
		padding: var(--space-6);
		gap: var(--space-4);
	}

	.inside {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-block-size: 0;
		padding: var(--space-4);
	}

	.hidden-card {
		border: 1px solid transparent;
		outline-color: transparent;
		background: var(--sift-card);
	}

	.head,
	.foot {
		display: flex;
		justify-content: space-between;
		gap: var(--space-2);
		font: var(--text-micro);
		letter-spacing: var(--tracking-micro);
		text-transform: uppercase;
		color: var(--sift-ink-2);
	}

	.place {
		font-variant-numeric: tabular-nums;
	}

	.brand {
		font: var(--text-label);
		font-family: var(--font-display);
		font-weight: 800;
		letter-spacing: normal;
		text-transform: none;
		color: var(--sift-accent-tint-1);
	}

	.card {
		display: flex;
		flex: 1;
		flex-direction: column;
		justify-content: flex-end;
		gap: var(--space-5);
		min-block-size: 0;
	}

	.card:not(.pictured) {
		justify-content: center;
	}

	.art {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-block-size: 0;
		min-inline-size: 0;
	}

	.picture {
		display: grid;
		flex: 1;
		grid-template-rows: minmax(0, 1fr);
		place-items: center;
		min-block-size: 0;
	}

	.fit {
		inline-size: 72%;
		max-block-size: 100%;
		aspect-ratio: 1;
	}

	.is-mark .fit {
		inline-size: 56%;
	}

	.is-picture .fit {
		inline-size: 100%;
		block-size: 100%;
		aspect-ratio: auto;
	}

	.fit.fit > :global(.avatar) {
		aspect-ratio: auto;
		block-size: 100%;
	}

	.framed {
		overflow: hidden;
		border-radius: var(--radius-md);
		box-shadow: var(--elev-3);
	}

	.is-mark .framed {
		overflow: visible;
		box-shadow: none;
	}

	.is-face .framed {
		border-radius: 50%;
		box-shadow:
			0 0 0 calc(var(--card-face) / 40) var(--sift-accent-tint-1),
			var(--elev-3);
	}

	.words {
		display: flex;
		flex: none;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		--text-figure: var(--story-text-hero);
	}

	.later {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.later.waiting {
		visibility: hidden;
	}

	.headline {
		margin: 0;
		font: var(--story-text-headline);
		text-wrap: balance;
		color: var(--sift-ink);
	}

	.number.wide {
		--text-figure: var(--story-text-hero-wide);
	}

	.number.far {
		--text-figure: var(--story-text-hero-far);
	}

	.context {
		margin: 0;
		font: var(--text-h3);
		font-weight: 500;
		text-wrap: pretty;
		color: var(--sift-ink);
	}

	.context :global(a),
	.context :global(strong) {
		font-weight: 700;
	}

	.headline,
	.context,
	.said {
		overflow-wrap: anywhere;
	}

	.said {
		margin: 0;
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		text-wrap: balance;
		color: var(--sift-ink);
	}

	.said.captioned,
	.said.long {
		font: var(--text-h2);
		letter-spacing: var(--tracking-h2);
	}

	.said.captioned.long {
		font: var(--text-h3);
	}

	.said.defines {
		font: var(--text-label);
		letter-spacing: normal;
		color: var(--sift-ink-2);
	}

	.micro .card {
		justify-content: flex-start;
		gap: var(--space-2);
	}

	.micro .said {
		font: var(--text-h2);
	}

	.micro .said.captioned {
		font: var(--text-body-sm);
		letter-spacing: normal;
		color: var(--sift-ink-2);
	}

	.tile .words {
		--text-figure: var(--tile-text-hero);
	}

	.tile .words > *,
	.tile .later > :global(*) {
		flex-shrink: 0;
	}

	.tile .words :global([data-cut]) {
		display: none;
	}

	.tile .words.mute {
		display: none;
	}

	.tile .headline {
		display: -webkit-box;
		overflow: hidden;
		font: var(--tile-text-headline);
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
	}

	.tile .art {
		--days-high: var(--tile-days-high);
		--podium-gap: var(--space-2);
		--podium-lead-gap: var(--space-1);
		overflow: hidden;
	}

	.tile .card {
		justify-content: safe flex-end;
		overflow: hidden;
	}

	.tile .card:not(.pictured) {
		justify-content: safe center;
	}

	.tile .art :global(.ranked-list) {
		flex: 1;
		min-block-size: 0;
	}

	.tile .art :global(:is(.ranked-list ol, ol.shares)) {
		flex: 1;
		flex-wrap: wrap;
		column-gap: var(--space-4);
		min-block-size: 0;
		overflow: hidden;
	}

	.tile .art :global(:is(.ranked-list li, ol.shares > li)) {
		inline-size: 100%;
	}

	.tile .said {
		display: -webkit-box;
		overflow: hidden;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: var(--said-lines, 5);
		line-clamp: var(--said-lines, 5);
	}

	.tile .said.captioned {
		-webkit-line-clamp: 3;
		line-clamp: 3;
	}

	.tile[data-design='picture'] .said {
		-webkit-line-clamp: 1;
		line-clamp: 1;
	}

	.tile[data-design='podium'] .said,
	.tile[data-design='marks'] .said {
		-webkit-line-clamp: 2;
		line-clamp: 2;
	}

	.tile .number.wide {
		--text-figure: var(--tile-text-hero-wide);
	}

	.tile .number.far,
	.tile .words:global([data-tight]) .number.number {
		--text-figure: var(--tile-text-hero-far);
	}

	.tile[data-shape='1x1'] .card {
		justify-content: safe flex-end;
	}

	@container tile (aspect-ratio > 3 / 2) {
		.tile .card {
			flex-direction: row-reverse;
			align-items: stretch;
		}

		.tile .words {
			flex: 1;
			justify-content: safe flex-end;
		}
	}

	@container tile (aspect-ratio > 3 / 2) and (height >= 250px) {
		.tile .card:not(.pictured) .words {
			--text-figure: var(--tile-text-hero-lone);
			align-items: center;
			justify-content: safe center;
			text-align: center;
		}

		.tile .card:not(.pictured) .number:is(.wide, .far) {
			--text-figure: var(--tile-text-hero-lone-far);
		}
	}

	@container tile (aspect-ratio > 3 / 2) and (height < 330px) {
		.tile .words:not(.quiet) .said {
			display: none;
		}
	}

	@container tile (height < 200px) {
		.tile:not([data-design='picture']) .words:not(.quiet) .said {
			display: none;
		}
	}

	@container tile (aspect-ratio > 3 / 2) and (height < 230px) {
		.tile :global(.tally) {
			display: none;
		}
	}

	@container tile (aspect-ratio > 3 / 2) and (height < 290px) {
		.tile .context {
			display: none;
		}
	}

	@container tile (height < 130px) {
		.tile .words,
		.tile .number.number {
			--text-figure: var(--tile-text-hero-far);
		}
	}

	@container tile (height < 200px) {
		.tile .card.pictured .words.quiet {
			display: none;
		}
	}

	@container tile (aspect-ratio > 3 / 2) and (height < 190px) {
		.tile .headline {
			-webkit-line-clamp: 1;
			line-clamp: 1;
		}
	}

	@container tile (height < 180px) {
		.tile .number :global(.label) {
			overflow: hidden;
			text-overflow: ellipsis;
			white-space: nowrap;
		}
	}

	@container tile (height < 180px) {
		.tile[data-shape='1x1'] .number :global(.label) {
			display: -webkit-box;
			white-space: normal;
			-webkit-box-orient: vertical;
			-webkit-line-clamp: 2;
			line-clamp: 2;
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.tile .clock :global(.count) {
			white-space: nowrap;
		}

		.tile[data-shape='1x1'] .number.clock {
			--text-figure: var(--tile-text-hero-far);
		}
	}

	@container tile (aspect-ratio > 3 / 2) and (width < 190px) {
		.tile .card:has(> .words:not(.quiet)) > .art {
			display: none;
		}
	}

	@container tile (height < 100px) {
		.tile > .inside {
			padding: var(--space-3);
		}
	}

	@container tile (height < 96px) {
		.tile[data-shape='1x1'] > .inside {
			padding: var(--space-2);
		}

		.tile[data-shape='1x1'] .number :global(.figure-card) {
			gap: 0;
		}
	}

	@container tile (height < 260px) {
		.tile .words.quiet .said {
			font: var(--text-h2);
			letter-spacing: var(--tracking-h2);
			-webkit-line-clamp: var(--said-lines, 3);
			line-clamp: var(--said-lines, 3);
		}
	}

	@container tile (height < 200px) {
		.tile .words.quiet .said {
			font: var(--tile-text-quiet);
			letter-spacing: normal;
		}
	}

	@container tile (height < 120px) {
		.tile[data-shape='1x1'] > .inside:has(.words.quiet) {
			padding: var(--space-2);
		}
	}

	.tile[data-design='picture'] .fit :global(.monogram) {
		place-items: start end;
		padding: var(--space-4);
		font: var(--text-display-lg);
	}

	.tile[data-design='picture'] .art {
		position: absolute;
		inset: 0;
	}

	.tile[data-design='picture'] .framed {
		border-radius: 0;
	}

	.tile[data-design='picture'] .fit :global(.avatar) {
		aspect-ratio: auto;
		block-size: 100%;
	}

	.tile[data-design='picture'] > .inside {
		padding: 0;
	}

	.tile[data-design='picture'] .head {
		position: relative;
		padding: var(--space-4) var(--space-4) 0;
	}

	.tile[data-design='picture'] .words {
		position: relative;
		padding: var(--space-4);
		background-color: color-mix(
			in srgb,
			var(--sift-accent-shade-2) var(--card-ground-scrim),
			transparent
		);
	}

	.mark {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.locked {
		position: relative;
		display: grid;
		flex: 1;
		place-items: center;
		min-block-size: var(--space-16);
		overflow: hidden;
		border-radius: var(--radius-md);
		color: var(--sift-ink-3);
	}

	.locked::before {
		content: '';
		position: absolute;
		inset: 0;
		background: var(--sift-surface-3);
		filter: blur(var(--blur-veil));
	}

	.locked > :global(*) {
		position: relative;
	}
</style>
