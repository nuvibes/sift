<script lang="ts">
	import { tick, untrack } from 'svelte';

	import { page } from '$app/state';
	import { api, isMissing } from '$lib/api/client';
	import BackButton from '$lib/components/common/BackButton.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import {
		keepAsCollections,
		readKeep,
		readSession,
		type KeepSheet,
		type SessionPath
	} from '$lib/components/insights/cards/kinds';
	import {
		encodeFilm,
		filmCard,
		filmName,
		filmOf,
		filmed,
		type Held
	} from '$lib/components/insights/deck-video';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import RecapCard, { savable } from '$lib/components/insights/RecapCard.svelte';
	import { groundOf } from '$lib/components/insights/cards/family';
	import { cardPicture, pictureName } from '$lib/components/insights/share-card';
	import { deliver } from '$lib/player/snapshot';
	import { INSIGHTS_WORDS } from '$lib/components/insights/words';
	import { arrive } from '$lib/shell/motion.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { readRecap, type Recap } from '$lib/library/recaps.svelte';
	import { clock } from '$lib/shell/clock.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const SEE_IT: Record<string, string> = {
		week: 'See this week in Insights',
		month: 'See this month in Insights',
		year: 'See this year in Insights'
	};

	const id = $derived(page.params.id ?? '');

	let at = $state(0);
	let turned = $state(1);
	let taking = $state(false);
	let recap = $state<Recap | null>(null);
	let missing = $state(false);
	let failed = $state(false);
	let failure: unknown = $state(null);

	const TURN = 32;

	function turn(by: number): void {
		if (!recap) return;
		const next = Math.min(recap.cards.length - 1, Math.max(0, at + by));
		if (next === at) return;
		turned = by;
		at = next;
	}

	function onkeydown(event: KeyboardEvent): void {
		const target = event.target as HTMLElement | null;
		if (target?.closest('input, textarea, [contenteditable="true"]')) return;
		if (event.key === 'ArrowRight') turn(1);
		else if (event.key === 'ArrowLeft') turn(-1);
		else return;
		event.preventDefault();
	}

	const place = (index: number) => (recap ? `${index + 1} of ${recap.cards.length}` : '');

	const ground = $derived(recap ? groundOf(recap.cards) : []);

	let square = $state(false);
	const nameOf = (period: string, index: number) =>
		square
			? pictureName(period, index).replace(/\.png$/, '-square.png')
			: pictureName(period, index);

	let list = $state<HTMLElement | null>(null);
	let controls = $state<HTMLElement | null>(null);

	async function take(): Promise<void> {
		const card = recap?.cards[at];
		if (!recap || !card || !savable(card) || taking) return;
		taking = true;
		try {
			const drawn = square
				? await laidOut(at)
				: list?.querySelector<HTMLElement>('[role="group"]:not([hidden]) .recap-card');
			const picture = drawn ? await cardPicture(drawn) : null;
			if (picture) await deliver(picture, nameOf(recap.period, at));
		} finally {
			staged = null;
			taking = false;
		}
	}

	let stage = $state<HTMLElement | null>(null);
	let staged = $state<number | null>(null);

	async function laidOut(index: number): Promise<HTMLElement | null> {
		staged = index;
		await tick();
		return stage?.querySelector<HTMLElement>('.recap-card') ?? null;
	}

	let untick = $state<Set<number>>(new Set());
	const savables = $derived(
		recap ? recap.cards.flatMap((card, index) => (savable(card) ? [index] : [])) : []
	);
	const picked = $derived(savables.filter((index) => !untick.has(index)));
	const leftOut = $derived(recap ? recap.cards.length - savables.length : 0);

	function pick(index: number, on: boolean): void {
		const next = new Set(untick);
		if (on) next.delete(index);
		else next.add(index);
		untick = next;
	}

	// quirk: A browser stops a page's downloads after a burst of ten
	const PACE_MS = 1100;
	let takingAll = $state<{ done: number; total: number } | null>(null);

	async function takeAll(): Promise<void> {
		if (!recap || taking) return;
		taking = true;
		takingAll = { done: 0, total: picked.length };
		try {
			for (const [n, index] of picked.entries()) {
				if (n > 0) await new Promise((wake) => setTimeout(wake, PACE_MS));
				const drawn = await laidOut(index);
				const picture = drawn ? await cardPicture(drawn) : null;
				if (picture) await deliver(new Blob([picture]), nameOf(recap.period, index));
				takingAll = { done: n + 1, total: picked.length };
			}
		} finally {
			staged = null;
			taking = false;
			takingAll = null;
		}
	}

	let filming = $state<{ done: number; total: number; encoding: boolean } | null>(null);

	async function film(): Promise<void> {
		if (!recap || filming) return;
		const page = getComputedStyle(document.body).backgroundColor;
		filming = { done: 0, total: savables.length, encoding: false };
		try {
			const frames: Held[] = [];
			for (const index of savables) {
				const drawn = await laidOut(index);
				const held = drawn ? await filmCard(drawn, recap.cards[index], page) : null;
				if (held) frames.push(...held);
				filming = { ...filming, done: filming.done + 1 };
			}
			staged = null;
			filming = { ...filming, encoding: true };
			const mp4 = await encodeFilm(recap.id, filmOf(frames));
			await deliver(mp4, filmName(recap.period));
		} catch (error) {
			toasts.show("Sift couldn't save the video", { tone: 'error', failure: error });
		} finally {
			staged = null;
			filming = null;
		}
	}

	type Named = { id: string; text: string };
	const LEAVABLE = new Set(['person', 'asset']);
	let takenOut = $state<string[]>([]);
	let leaving = $state<Named[] | null>(null);
	let leaveTicks = $state<Set<string>>(new Set());

	function namedOn(index: number): Named[] {
		const card = recap?.cards[index];
		if (!card || card.hidden) return [];
		const pieces = [...card.statement, ...(card.rows ?? []).map((row) => row.piece)];
		const found = new Map<string, Named>();
		for (const piece of pieces) {
			if (piece.id && piece.kind && LEAVABLE.has(piece.kind) && !piece.gone)
				found.set(piece.id, { id: piece.id, text: piece.text });
		}
		return [...found.values()];
	}

	function openLeave(): void {
		leaving = namedOn(at);
		leaveTicks = new Set(takenOut.filter((one) => leaving?.some((named) => named.id === one)));
	}

	function leaveTick(key: string, on: boolean): void {
		const next = new Set(leaveTicks);
		if (on) next.add(key);
		else next.delete(key);
		leaveTicks = next;
	}

	async function leave(): Promise<void> {
		if (!recap || !leaving) return;
		const of = recap.id;
		const shown = new Set(leaving.map((one) => one.id));
		const ids = [...takenOut.filter((one) => !shown.has(one)), ...leaveTicks];
		try {
			await api.put(`/insights/recaps/${encodeURIComponent(of)}/left-out`, {
				body: { ids }
			});
			if (recap?.id !== of) return;
			takenOut = ids;
			leaving = null;
			await read(id);
		} catch (error) {
			toasts.show("Sift couldn't save your change to this recap", {
				tone: 'error',
				failure: error
			});
		}
	}

	let sessionPath = $state<SessionPath | null>(null);

	const keeps = $derived(
		recap?.period.startsWith('year:') === true &&
			recap.cards[at]?.kind === 'closing' &&
			session.isAdmin
	);
	let sheet = $state<KeepSheet | null>(null);
	let keepTicks = $state<Set<string>>(new Set());
	let keeping = $state(false);

	async function openKeep(): Promise<void> {
		if (!recap) return;
		const of = recap.id;
		try {
			const lists = await readKeep(of);
			if (recap?.id !== of) return;
			sheet = lists;
			keepTicks = new Set(
				lists.lists.filter((one) => one.ticked && !one.kept).map((one) => one.key)
			);
		} catch (error) {
			toasts.show("Sift couldn't load this recap's Collections", { tone: 'error', failure: error });
		}
	}

	function keepTick(key: string, on: boolean): void {
		const next = new Set(keepTicks);
		if (on) next.add(key);
		else next.delete(key);
		keepTicks = next;
	}

	async function keep(): Promise<void> {
		if (!sheet || keeping) return;
		const from = sheet;
		keeping = true;
		try {
			const kept = await keepAsCollections(from.lists.filter((one) => keepTicks.has(one.key)));
			if (sheet === from) sheet = null;
			const named = kept.flatMap((one, n) => [
				n ? ', ' : '',
				thing('collection', one.id, one.name)
			]);
			toasts.show(kept.length ? ['Sift created ', ...named] : 'Nothing new to keep', {
				tone: 'success'
			});
		} catch (error) {
			toasts.show("Sift couldn't create the Collections", { tone: 'error', failure: error });
		} finally {
			keeping = false;
		}
	}

	let fitted = $state<string | undefined>(undefined);

	function fit(): void {
		if (!list || !controls) return;
		const card = list.getBoundingClientRect();
		const room = window.innerHeight - card.top;
		const below = 2 * (controls.getBoundingClientRect().bottom - card.bottom);
		fitted = `${Math.floor(((room - below) * 9) / 16)}px`;
	}

	const deck = $derived(recap?.id);
	$effect(() => {
		if (deck === undefined || !list || !controls) return;
		untrack(fit);
		let gone = false;
		if ('fonts' in document) {
			void document.fonts.ready.then(() => {
				if (!gone) fit();
			});
		}
		return () => {
			gone = true;
		};
	});

	let asked = 0;

	async function read(which: string): Promise<void> {
		const mine = ++asked;
		try {
			const got = await readRecap(which);
			if (mine !== asked) return;
			recap = got;
			takenOut = (got as Recap & { left_out?: string[] }).left_out ?? takenOut;
			at = Math.min(at, Math.max(0, got.cards.length - 1));
			missing = false;
			failed = false;
			const path = got.cards.some((card) => card.kind === 'session' && !card.hidden)
				? await readSession(got.id).catch(() => null)
				: null;
			if (mine === asked) sessionPath = path;
		} catch (error) {
			if (mine !== asked) return;
			if (isMissing(error)) {
				recap = null;
				missing = true;
			} else {
				[failed, failure] = [true, error];
			}
		}
	}

	$effect(() => {
		const which = id;
		untrack(() => {
			recap = null;
			sessionPath = null;
			sheet = null;
			leaving = null;
			takenOut = [];
			untick = new Set();
			at = 0;
			missing = false;
			failed = false;
			void read(which);
		});
	});

	reloadOnLibraryChange(() => read(id));

	let clockSeen = untrack(() => clock.hours);
	$effect(() => {
		const now = clock.hours;
		if (now === clockSeen) return;
		clockSeen = now;
		untrack(() => void read(id));
	});

	const kind = $derived(recap?.period.split(':')[0] ?? '');
	const onInsights = $derived(
		recap && recap.first_day && SEE_IT[kind]
			? {
					label: SEE_IT[kind],
					href: `/insights?period=${kind}&at=${encodeURIComponent(recap.first_day)}`
				}
			: null
	);

	const crumbs = $derived<Crumb[]>([
		{ label: 'Insights', href: '/insights' },
		{ label: 'Recaps', href: '/insights/recaps' },
		{ label: recap?.title ?? 'Recap' }
	]);
</script>

<svelte:head><title>Recap</title></svelte:head>
<svelte:window onresize={fit} />

<PageFrame {crumbs} measure>
	{#snippet header()}
		<PageHeader title={recap?.heading ?? 'Recap'}>
			{#snippet lede()}{recap?.span ?? ''}{/snippet}
		</PageHeader>
	{/snippet}

	{#if missing}
		<Empty scope="page">Sift couldn't find this recap. Your recaps are listed on Insights.</Empty>
		<BackButton to="/insights" label="Insights" />
	{:else if failed}
		<Problem {failure} message="Sift couldn't open this recap." />
	{:else if !recap}
		<Skeleton shape="block" />
	{:else}
		<div class="recap">
			{#if recap.hidden_line}
				<Note icon="visibility_off">{recap.hidden_line}</Note>
			{/if}

			<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
			<section
				class="story"
				aria-roledescription="carousel"
				aria-label={recap.heading}
				tabindex="0"
				style:--deck-width={fitted}
				{onkeydown}
			>
				<div class="progress" aria-hidden="true">
					{#each recap.cards as card, index (`${card.id}-${index}`)}
						<span class="segment" class:read={index <= at}></span>
					{/each}
				</div>
				<div class="cards" bind:this={list}>
					{#each recap.cards as card, index (`${card.id}-${index}`)}
						<div
							role="group"
							aria-roledescription="slide"
							aria-label={place(index)}
							hidden={index !== at}
						>
							{#if index === at}
								<div class="turned" in:arrive={{ x: turned * TURN, pace: 'slow' }}>
									<RecapCard
										{card}
										heading={recap.title}
										place={place(index)}
										foot={recap.span}
										session={sessionPath}
										{ground}
									/>
								</div>
							{/if}
						</div>
					{/each}
				</div>
				<div class="controls" bind:this={controls}>
					<Hint heading={INSIGHTS_WORDS.earlier} sentence={at === 0 ? GREYED.firstCard : ''}>
						<Button
							icon="chevron_left"
							tone="ghost"
							aria-label={INSIGHTS_WORDS.earlier}
							disabled={at === 0}
							onclick={() => turn(-1)}
						/>
					</Hint>
					<Hint
						heading={namedOn(at).length === 0
							? 'Remove from recap'
							: 'Choose People and files to remove from the whole recap'}
						sentence={namedOn(at).length === 0 ? GREYED.noNamesOnCard : ''}
					>
						<Button
							icon="close"
							tone="ghost"
							disabled={namedOn(at).length === 0 || taking}
							onclick={openLeave}
						>
							Remove from recap
						</Button>
					</Hint>
					<Hint
						heading={savable(recap.cards[at])
							? 'Save this card as a picture to your screenshots folder'
							: 'Save as picture'}
						sentence={savable(recap.cards[at]) ? '' : GREYED.cardNotSaved}
					>
						<Button
							icon="save"
							tone="ghost"
							disabled={!savable(recap.cards[at]) || taking}
							onclick={() => void take()}
						>
							Save as picture
						</Button>
					</Hint>
					<Hint
						heading={INSIGHTS_WORDS.later}
						sentence={at === recap.cards.length - 1 ? GREYED.lastCard : ''}
					>
						<Button
							icon="chevron_right"
							tone="ghost"
							aria-label={INSIGHTS_WORDS.later}
							disabled={at === recap.cards.length - 1}
							onclick={() => turn(1)}
						/>
					</Hint>
				</div>
				<div class="deck-saves">
					<Hint
						onlyWhy
						heading="Include this card in the pictures"
						sentence={savable(recap.cards[at]) ? '' : GREYED.cardNotSaved}
					>
						<Checkbox
							state={savable(recap.cards[at]) && !untick.has(at) ? 'on' : 'off'}
							disabled={!savable(recap.cards[at])}
							label="Include this card in the pictures"
							onchange={(next) => pick(at, next === 'on')}
						/>
					</Hint>
					<span class="pick" aria-hidden="true">Include this card in the pictures</span>
					<Checkbox
						state={square ? 'on' : 'off'}
						disabled={momentary(taking || filming !== null)}
						label="Square pictures"
						onchange={(next) => (square = next === 'on')}
					/>
					<span class="pick" aria-hidden="true">Square pictures</span>
					<Hint
						onlyWhy
						heading="Save as pictures"
						sentence={savables.length === 0
							? GREYED.noCardsToSave
							: picked.length === 0
								? GREYED.nothingTicked
								: ''}
					>
						<Button
							icon="photo_library"
							tone="ghost"
							disabled={picked.length === 0 || taking || filming !== null}
							onclick={() => void takeAll()}
						>
							{picked.length === savables.length
								? 'Save all as pictures'
								: `Save ${picked.length} as pictures`}
						</Button>
					</Hint>
					{#if filmed(recap.period)}
						<Hint
							onlyWhy
							heading="Save as video"
							sentence={savables.length > 0 ? '' : GREYED.noCardsToSave}
						>
							<Button
								icon="save"
								tone="ghost"
								disabled={savables.length === 0 || taking || filming !== null}
								onclick={() => void film()}
							>
								Save as video
							</Button>
						</Hint>
					{/if}
					{#if keeps}
						<Button icon="bookmark_add" tone="ghost" onclick={() => void openKeep()}>
							Keep as Collections
						</Button>
					{/if}
				</div>
				{#if leftOut > 0}
					<p class="left-out">
						You can save {savables.length} of {recap.cards.length} cards. {leftOut}
						{leftOut === 1 ? 'names' : 'name'} something hidden.
					</p>
				{/if}
				{#if takingAll}
					<ProgressBar
						value={takingAll.done}
						max={takingAll.total}
						label={`Saving pictures: ${takingAll.done} of ${takingAll.total}`}
					/>
				{/if}
				{#if filming}
					<ProgressBar
						value={filming.encoding ? null : filming.done}
						max={filming.total}
						label={filming.encoding
							? 'Creating the video file'
							: `Drawing the video: ${filming.done} of ${filming.total} cards`}
					/>
				{/if}
			</section>

			<div
				class="stage"
				class:square={square && filming === null}
				bind:this={stage}
				aria-hidden="true"
				inert
			>
				{#if staged !== null && recap.cards[staged]}
					<RecapCard
						card={recap.cards[staged]}
						heading={recap.title}
						place={place(staged)}
						foot={recap.span}
						session={sessionPath}
						size={square && filming === null ? 'tile' : 'story'}
						shape="2x2"
						{ground}
						build={false}
					/>
				{/if}
			</div>

			<Modal
				open={sheet !== null}
				onOpenChange={(open) => {
					if (!open) sheet = null;
				}}
				title="Keep as Collections"
				description="Save these files as Collections, so you can open them again at any time. Select which lists to save."
			>
				{#snippet children()}
					<ul class="keep">
						{#each sheet?.lists ?? [] as one (one.key)}
							<li>
								{#if one.kept}
									<a href={`/collections/${one.kept}`}>{one.name}</a>
									<span class="kept">Already kept</span>
								{:else}
									<Checkbox
										state={keepTicks.has(one.key) ? 'on' : 'off'}
										label={one.name}
										onchange={(next) => keepTick(one.key, next === 'on')}
									/>
									<span>{one.name}</span>
									<span class="kept">{filesSaid(one.asset_ids.length)}</span>
								{/if}
							</li>
						{/each}
					</ul>
				{/snippet}
				{#snippet footer()}
					<Hint onlyWhy heading="Keep" sentence={keepTicks.size > 0 ? '' : GREYED.nothingTicked}>
						<Button disabled={keepTicks.size === 0 || keeping} onclick={() => void keep()}>
							Keep
						</Button>
					</Hint>
				{/snippet}
			</Modal>

			<Modal
				open={leaving !== null}
				onOpenChange={(open) => {
					if (!open) leaving = null;
				}}
				title="Remove from recap"
				description="Select the People and files you don't want in this recap. Sift then creates the recap and its pictures again."
			>
				{#snippet children()}
					<ul class="keep">
						{#each leaving ?? [] as one (one.id)}
							<li>
								<Checkbox
									state={leaveTicks.has(one.id) ? 'on' : 'off'}
									label={one.text}
									onchange={(next) => leaveTick(one.id, next === 'on')}
								/>
								<span>{one.text}</span>
							</li>
						{/each}
					</ul>
				{/snippet}
				{#snippet footer()}
					<Button icon="save" onclick={() => void leave()}>Save</Button>
				{/snippet}
			</Modal>

			{#if onInsights}
				<a class="see-it" href={onInsights.href}>{onInsights.label}</a>
			{:else}
				<BackButton to="/insights" label="Insights" />
			{/if}
		</div>
	{/if}
</PageFrame>

<style>
	.recap {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-4);
	}

	.story {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		inline-size: min(
			100%,
			var(--story-width),
			max(var(--story-width) * 2 / 3, var(--deck-width, var(--story-width)))
		);
	}

	.progress {
		display: flex;
		gap: var(--space-1);
	}

	.segment {
		flex: 1;
		block-size: var(--chart-mark-gap);
		border-radius: var(--radius-sm);
		background: var(--sift-surface-4);
		transition: background-color var(--dur-fast) var(--ease);
	}

	.segment.read {
		background: var(--sift-accent-tint-1);
	}

	.cards {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.turned {
		display: grid;
	}

	.controls,
	.deck-saves {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
	}

	.deck-saves {
		flex-wrap: wrap;
	}

	.pick {
		margin-inline-end: var(--space-2);
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.left-out {
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-3);
		text-align: center;
	}

	.stage {
		position: absolute;
		inset-block-start: 0;
		inset-inline-start: 0;
		inline-size: var(--story-width);
		clip-path: inset(50%);
		pointer-events: none;
	}

	.stage.square {
		inline-size: calc(var(--story-width) * 4 / 3);
		block-size: calc(var(--story-width) * 4 / 3);
	}

	.keep {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.keep li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.kept {
		margin-inline-start: auto;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.see-it {
		inline-size: fit-content;
		border-radius: var(--radius-sm);
		font: var(--text-body);
		color: var(--sift-accent-text);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition: text-decoration-color var(--dur-instant) var(--ease);
	}

	.see-it:hover,
	.see-it:focus-visible {
		text-decoration-color: currentColor;
	}
</style>
