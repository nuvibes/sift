<script lang="ts">
	/* NOT ON THE GALLERY: this drives whatever the desk offers over the live socket, and everything it is made of (the buttons, the segmented tabs, the sheets, the strip) is on the gallery already. */
	import { onMount, type Snippet } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import Button from '$lib/components/common/Button.svelte';
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Drawer from '$lib/components/common/Drawer.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import Heart from '$lib/components/common/Heart.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Slider from '$lib/components/common/Slider.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import LayoutGlyph from '$lib/components/theater/LayoutGlyph.svelte';
	import Transport from '$lib/components/player/Transport.svelte';
	import type { IconName } from '$lib/design/icons';
	import { thumbUrl } from '$lib/entity/art';
	import { whenNear } from '$lib/grid/near';
	import { lengthClock, playheadClock } from '$lib/shell/duration';
	import { LOOP_MODES } from '$lib/player/loop-modes';
	import { SKIP_SECONDS } from '$lib/player/skip';
	import { LAST_SECONDS } from '$lib/player/snapshot';
	import { LAYOUTS } from '$lib/theater/layouts';
	import type { RemoteAction } from '$lib/shell/shortcuts';
	import {
		COPY,
		LOOP_STEPS,
		TIMER_SECONDS,
		cellLabel,
		clipWords,
		counterName,
		timerWords,
		whatPlays
	} from './copy';
	import { remoteList } from './screens.svelte';
	import { sentenceOf } from '$lib/tips/hints';
	import type { ScreenOut } from './wire';
	import { GREYED } from '$lib/tips/greyed';

	onMount(() => remoteList.watch());

	const HOLD_MS = 1_500;

	const DRAG_EVERY_MS = 250;

	const screens = $derived(remoteList.live);
	const screen = $derived(remoteList.current);
	const offers = $derived(new Set<RemoteAction>(screen?.supports ?? []));
	const wall = $derived(screen?.surface === 'theater');

	let layoutsOpen = $state(false);
	let wallBar = $state<HTMLElement | null>(null);

	let heldPosition = $state<{ screen: string; value: number; at: number } | null>(null);
	let heldVolume = $state<{ screen: string; value: number; at: number } | null>(null);
	let lastDrag = 0;

	function held(
		hold: { screen: string; value: number; at: number } | null,
		one: ScreenOut
	): number | null {
		if (hold === null || hold.screen !== one.screen) return null;
		return remoteList.at - hold.at < HOLD_MS ? hold.value : null;
	}

	const position = $derived(
		screen === null ? 0 : (held(heldPosition, screen) ?? remoteList.positionOf(screen))
	);
	const volume = $derived(screen === null ? 0 : (held(heldVolume, screen) ?? screen.volume));

	const seekVerb = $derived<RemoteAction>(wall ? 'theater.seekTo' : 'player.seekTo');
	const volumeVerb = $derived<RemoteAction>(wall ? 'theater.volumeTo' : 'player.volumeTo');
	const muteVerb = $derived<RemoteAction>(wall ? 'theater.mute' : 'player.mute');
	const backVerb = $derived<RemoteAction>(wall ? 'theater.back' : 'player.back');
	const forwardVerb = $derived<RemoteAction>(wall ? 'theater.forward' : 'player.forward');
	const previousVerb = $derived<RemoteAction>(wall ? 'theater.previous' : 'player.previous');
	const nextVerb = $derived<RemoteAction>(wall ? 'theater.next' : 'player.next');
	const playVerb = $derived<RemoteAction>(wall ? 'theater.pause' : 'player.playPause');
	const cornerVerb = $derived<RemoteAction>(wall ? 'theater.corner' : 'player.corner');
	const repeatVerb = $derived<RemoteAction>(wall ? 'theater.repeat' : 'player.repeat');
	const shuffleVerb = $derived<RemoteAction>(wall ? 'theater.shuffle' : 'player.shuffle');
	const wallHoldOnly = $derived(wall && !offers.has(playVerb) && offers.has('theater.pauseAll'));

	const going = $derived(
		screen === null ? false : wall ? screen.playing && !(screen.cell_held ?? false) : screen.playing
	);
	const silent = $derived(
		screen === null ? false : wall ? screen.muted || (screen.cell_muted ?? false) : screen.muted
	);

	const scrubbable = $derived(!(wall && (screen?.every_cell ?? false)));

	const repeat = $derived(screen?.repeat ?? 'loop_all');
	const shuffled = $derived(screen?.shuffle ?? false);
	const marks = $derived(Math.min(2, Math.max(0, screen?.loop_marks ?? 0)));
	const qualities = $derived(screen?.qualities ?? []);
	const cellFiles = $derived(screen?.cell_files ?? []);
	const near = new SvelteSet<number>();
	const blank = new SvelteSet<string>();
	const presets = $derived(screen?.presets ?? []);

	function send(action: RemoteAction, value: number | null = null) {
		if (screen === null) return;
		void remoteList.send(screen.screen, action, value);
	}

	function seek(value: number, final: boolean) {
		if (screen === null) return;
		heldPosition = { screen: screen.screen, value, at: remoteList.at };
		if (final) send(seekVerb, value);
	}

	function level(value: number, final: boolean) {
		if (screen === null) return;
		heldVolume = { screen: screen.screen, value, at: remoteList.at };
		const now = performance.now();
		if (!final && now - lastDrag < DRAG_EVERY_MS) return;
		lastDrag = now;
		send(volumeVerb, value);
	}

	function titleOf(one: ScreenOut): string {
		return one.surface === 'theater' ? `${one.label}, ${COPY.wall}` : one.label;
	}

	function pick(which: string) {
		remoteList.pick(which);
	}

	function nextRepeat(): number {
		return (LOOP_MODES.indexOf(repeat) + 1) % LOOP_MODES.length;
	}
</script>

{#snippet verb(
	icon: IconName,
	word: string,
	action: RemoteAction | null,
	onpress: () => void,
	options: { lit?: boolean; filled?: boolean; why?: string } = {}
)}
	{@const able = action !== null && offers.has(action)}
	<Hint heading={word} sentence={able ? '' : sentenceOf(options.why ?? COPY.notHere)} stretch>
		<Button
			tone="ghost"
			{icon}
			iconSize={20}
			iconFilled={options.filled ?? false}
			pressed={able ? (options.lit ?? undefined) : undefined}
			disabled={!able}
			onclick={onpress}
		>
			{word}
		</Button>
	</Hint>
{/snippet}

{#snippet chooser(
	icon: IconName,
	word: string,
	action: RemoteAction,
	options: { why?: string; lit?: boolean; under?: Element | null },
	rows: Snippet
)}
	{#if offers.has(action) && !options.why}
		<MenuButton label={word} under={options.under}>
			{#snippet trigger({ props })}
				<Button {...props} tone="ghost" {icon} iconSize={20} pressed={options.lit}>{word}</Button>
			{/snippet}
			{@render rows()}
		</MenuButton>
	{:else}
		{@render verb(icon, word, null, () => {}, { why: options.why })}
	{/if}
{/snippet}

<div class="remote">
	{#if !remoteList.read && remoteList.problem === null}
		<Loading><RowSkeleton lines={1} ends={['press']} /></Loading>
	{:else if screen === null}
		{#if remoteList.problem !== null}<Problem message={remoteList.problem} />{/if}
		<Empty scope="page" icon="settings_remote" title={COPY.emptyTitle}>
			{#if remoteList.notOffering > 0}<span class="holding-back">
					{COPY.notOffering}
				</span>{:else}{COPY.empty}{/if}
		</Empty>
	{:else}
		<section aria-label={screen.label}>
			<Panel>
				<SectionHeading>
					{#if wall}
						{screen.every_cell ? COPY.everyCell : cellLabel(screen.focused ?? 0)}:
					{/if}
					{whatPlays(screen, remoteList.names) ?? (going ? COPY.playing : COPY.paused)}
				</SectionHeading>

				{#if offers.has(seekVerb) && screen.length !== null}
					<Hint heading={COPY.position} sentence={scrubbable ? '' : COPY.positionOfEvery} stretch>
						<div class="band grow">
							<Slider
								class="track"
								label={COPY.position}
								value={position}
								min={0}
								max={screen.length}
								step={1}
								disabled={!scrubbable}
								valueText={`${playheadClock(position, screen.length)} of ${lengthClock(screen.length)}`}
								oninput={(value) => seek(value, false)}
								onchange={(value) => seek(value, true)}
							/>
						</div>
					</Hint>
				{/if}
				{#if screen.length !== null && !scrubbable}
					<p class="times why">{COPY.positionOfEvery}</p>
				{:else if screen.length !== null}
					<p class="times">
						<span>{playheadClock(position, screen.length)}</span>
						<span>{lengthClock(screen.length)}</span>
					</p>
				{/if}

				{#if offers.has(backVerb) || offers.has(forwardVerb)}
					<div class="row skips">
						{#if offers.has(backVerb)}
							<Tooltip label={COPY.back}>
								<Button
									tone="ghost"
									icon="replay_5"
									iconSize={28}
									aria-label={COPY.back}
									onclick={() => send(backVerb, SKIP_SECONDS)}
								/>
							</Tooltip>
						{/if}
						{#if offers.has(forwardVerb)}
							<Tooltip label={COPY.forward}>
								<Button
									tone="ghost"
									icon="forward_5"
									iconSize={28}
									aria-label={COPY.forward}
									onclick={() => send(forwardVerb, SKIP_SECONDS)}
								/>
							</Tooltip>
						{/if}
					</div>
				{/if}

				<div class="row transport">
					<Transport
						playing={wallHoldOnly ? screen.playing : going}
						playable={offers.has(playVerb) || wallHoldOnly}
						playWhy={COPY.notHere}
						onplay={() =>
							wallHoldOnly
								? send('theater.pauseAll', screen.playing ? 1 : 0)
								: send(playVerb, wall ? (going ? 1 : 0) : going ? 0 : 1)}
						onback={offers.has(previousVerb) ? () => send(previousVerb) : undefined}
						onforward={offers.has(nextVerb) ? () => send(nextVerb) : undefined}
						repeat={{
							mode: repeat,
							onpress: () => send(repeatVerb, nextRepeat()),
							why: offers.has(repeatVerb) ? undefined : COPY.notHere
						}}
						shuffle={{
							on: shuffled,
							onpress: () => send(shuffleVerb, shuffled ? 0 : 1),
							why: offers.has(shuffleVerb) ? undefined : COPY.notHere
						}}
						keyboard={null}
					/>
				</div>

				<div class="row">
					{#if offers.has(muteVerb)}
						<Tooltip label={silent ? COPY.unmute : COPY.mute}>
							<Button
								tone="ghost"
								icon={silent || volume === 0 ? 'volume_off' : 'volume_up'}
								aria-label={silent ? COPY.unmute : COPY.mute}
								onclick={() => send(muteVerb, silent ? 0 : 1)}
							/>
						</Tooltip>
					{/if}
					{#if offers.has(volumeVerb)}
						<div class="band grow">
							<Slider
								class="track"
								label={COPY.volume}
								value={volume}
								min={0}
								max={100}
								step={1}
								valueText={`${volume}%`}
								oninput={(value) => level(value, false)}
								onchange={(value) => level(value, true)}
							/>
						</div>
					{:else}
						<span class="grow"></span>
					{/if}
					{#if offers.has(cornerVerb)}
						<Tooltip label={COPY.corner}>
							<Button
								tone="ghost"
								icon="picture_in_picture"
								aria-label={COPY.corner}
								onclick={() => send(cornerVerb)}
							/>
						</Tooltip>
					{/if}
					<Hint heading={COPY.fill} sentence={sentenceOf(COPY.fillAtTheDesk)}>
						<Button tone="ghost" icon="fullscreen" aria-label={COPY.fill} disabled />
					</Hint>
				</div>

				{#if !wall && (offers.has('player.favorite') || offers.has('player.count'))}
					<div class="row marks">
						{#if offers.has('player.favorite')}
							<Heart
								favorite={screen.favorite ?? false}
								size={20}
								onchange={(on) => send('player.favorite', on ? 1 : 0)}
							/>
						{/if}
						{#if offers.has('player.count')}
							<Tooltip label={COPY.oneMore}>
								<Button
									tone="ghost"
									icon="water_drop"
									iconSize={20}
									iconFilled={(screen.count ?? 0) > 0}
									aria-label={counterName(screen.count ?? 0)}
									onclick={() => send('player.count')}
								>
									{screen.count ?? 0}
								</Button>
							</Tooltip>
						{/if}
					</div>
				{/if}

				<div class="head">
					{#if screens.length > 1}
						<Select
							label={COPY.screens}
							value={screen.screen}
							options={screens.map((one) => ({ value: one.screen, label: titleOf(one) }))}
							onValueChange={pick}
						/>
					{:else}
						<p class="label">{titleOf(screen)}</p>
					{/if}
				</div>
				{#if remoteList.notOffering > 0}
					<p class="holding-back">{COPY.notOffering}</p>
				{/if}

				{#if wall}
					<div class="verbs" role="group" aria-label={COPY.wall} bind:this={wallBar}>
						{@render verb(
							screen.playing ? 'autostop' : 'autoplay',
							screen.playing ? COPY.pauseAll : COPY.playAll,
							'theater.pauseAll',
							() => send('theater.pauseAll', screen.playing ? 1 : 0),
							{ lit: screen.playing }
						)}
						{@render verb(
							screen.muted ? 'volume_off' : 'volume_up',
							screen.muted ? COPY.soundOn : COPY.silenceAll,
							'theater.muteAll',
							() => send('theater.muteAll', screen.muted ? 0 : 1),
							{ lit: screen.muted }
						)}
						{@render verb('view_array', COPY.layouts, 'theater.layout', () => (layoutsOpen = true))}
						{#snippet presetRows()}
							<ContextMenuGroup>
								{#if presets.length === 0}
									<ContextMenuItem
										label={COPY.noPresets}
										disabled
										why={GREYED.noSavedLayouts}
										onselect={() => {}}
									/>
								{/if}
								{#each presets as name, at (at)}
									<ContextMenuItem label={name} onselect={() => send('theater.preset', at)} />
								{/each}
							</ContextMenuGroup>
						{/snippet}
						{@render chooser(
							'table_view',
							COPY.presets,
							'theater.preset',
							{ under: wallBar },
							presetRows
						)}
					</div>

					{#if screen.cells > 0}
						<div class="cells" role="group" aria-label={COPY.cells}>
							{#each Array.from({ length: screen.cells }, (_, index) => index) as index (index)}
								{@const shows = cellFiles[index]}
								<ChoiceCard
									role="button"
									name={cellLabel(index)}
									chosen={!screen.every_cell && screen.focused === index}
									onchoose={() => send('theater.cell', index)}
								>
									{#snippet preview()}
										{#if shows?.file && !blank.has(shows.file)}
											{@const file = shows.file}
											<img
												class="thumb"
												src={near.has(index) ? thumbUrl({ id: file }) : undefined}
												alt=""
												onerror={() => blank.add(file)}
												{@attach whenNear(() => near.add(index))}
											/>
										{:else if shows?.hidden}
											<img
												class="thumb"
												src={near.has(index) ? thumbUrl({ id: '', concealed: true }) : undefined}
												alt=""
												{@attach whenNear(() => near.add(index))}
											/>
										{:else}
											<span class="thumb"></span>
										{/if}
									{/snippet}
								</ChoiceCard>
							{/each}
							{#if offers.has('theater.everyCell') && screen.cells > 1}
								<span class="every">
									<ChoiceCard
										role="button"
										dense
										name={COPY.everyCell}
										chosen={screen.every_cell}
										onchoose={() => send('theater.everyCell')}
									/>
								</span>
							{/if}
						</div>
					{/if}
				{/if}

				<Fold section summary={COPY.drawer} open={false} remember="sift.remote.drawer">
					<div class="verbs" role="group" aria-label={COPY.drawer}>
						{#snippet qualityRows()}
							<ContextMenuGroup>
								{#each qualities as name, at (at)}
									<ContextMenuItem
										label={name}
										checked={screen?.quality === at}
										onselect={() => send(wall ? 'theater.quality' : 'player.quality', at)}
									/>
								{/each}
							</ContextMenuGroup>
						{/snippet}
						{#snippet clipRows()}
							<ContextMenuGroup>
								{#each LAST_SECONDS as seconds (seconds)}
									<ContextMenuItem
										label={clipWords(seconds)}
										onselect={() => send('player.clip', seconds)}
									/>
								{/each}
							</ContextMenuGroup>
						{/snippet}
						{#snippet timerRows()}
							<ContextMenuGroup>
								{#each TIMER_SECONDS as seconds (seconds)}
									<ContextMenuItem
										label={timerWords(seconds)}
										checked={(screen?.timer ?? 0) === seconds}
										onselect={() => send('theater.timer', seconds)}
									/>
								{/each}
							</ContextMenuGroup>
						{/snippet}
						{#if wall}
							{@render verb('all_inclusive', LOOP_STEPS[marks], 'theater.loop', () =>
								send('theater.loop')
							)}
							{@render verb(
								'bookmark_add',
								COPY.saveLoop,
								marks === 2 ? 'theater.saveLoop' : null,
								() => send('theater.saveLoop'),
								{ why: COPY.markBoth }
							)}
							{@render verb('casino', COPY.randomize, 'theater.random', () =>
								send('theater.random')
							)}
							{@render chooser(
								'video_settings',
								COPY.quality,
								'theater.quality',
								{ why: qualities.length > 1 ? undefined : COPY.oneSize },
								qualityRows
							)}
							{@render verb('cognition_2', COPY.stats, null, () => {}, {
								why: COPY.statsAtTheDesk
							})}
							{@render verb('hearing', COPY.solo, 'theater.solo', () => send('theater.solo'))}
							{@render chooser(
								'timer',
								COPY.timer,
								'theater.timer',
								{ lit: (screen.timer ?? 0) > 0 },
								timerRows
							)}
						{:else}
							{@render chooser('content_cut', COPY.clip, 'player.clip', {}, clipRows)}
							{@render verb('screenshot_region', COPY.screenshot, null, () => {}, {
								why: COPY.screenshotAtTheDesk
							})}
							{@render chooser(
								'video_settings',
								COPY.quality,
								'player.quality',
								{ why: qualities.length > 1 ? undefined : COPY.oneSize },
								qualityRows
							)}
							{@render verb('casino', COPY.randomize, 'player.random', () => send('player.random'))}
							{@render verb('all_inclusive', LOOP_STEPS[marks], 'player.loop', () =>
								send('player.loop')
							)}
							{@render verb(
								'bookmark_add',
								COPY.saveLoop,
								marks === 2 ? 'player.saveLoop' : null,
								() => send('player.saveLoop'),
								{ why: COPY.markBoth }
							)}
							{@render verb('cognition_2', COPY.stats, null, () => {}, {
								why: COPY.statsAtTheDesk
							})}
						{/if}
					</div>
				</Fold>

				{#if remoteList.problem !== null}
					<Problem message={remoteList.problem} />
				{/if}
			</Panel>
		</section>

		{#if wall}
			<Drawer side="bottom" label={COPY.layouts} bind:open={layoutsOpen}>
				<div class="layouts">
					{#each LAYOUTS as one, at (one.id)}
						<ChoiceCard
							role="button"
							name={one.label}
							chosen={screen.layout === at}
							onchoose={() => {
								send('theater.layout', at);
								layoutsOpen = false;
							}}
						>
							{#snippet preview()}
								<span class="shape"><LayoutGlyph shape={one} /></span>
							{/snippet}
						</ChoiceCard>
					{/each}
				</div>
			</Drawer>
		{/if}
	{/if}
</div>

<style>
	.remote {
		--control-height: var(--touch-target);
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.head {
		display: flex;
		align-items: center;
		min-block-size: var(--touch-target);
	}

	.label {
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	p.holding-back {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.band {
		display: flex;
		align-items: center;
		min-block-size: var(--touch-target);
	}

	.grow {
		flex: 1;
		min-inline-size: 0;
	}

	.band :global(.track) {
		inline-size: 100%;
		block-size: var(--touch-target);
	}

	.times {
		display: flex;
		justify-content: space-between;
		margin: 0;
		font: var(--text-data);
		color: var(--sift-ink-2);
	}

	.times.why {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.shape {
		display: inline-flex;
		color: var(--sift-ink-2);
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.transport,
	.skips {
		justify-content: center;
	}

	.marks {
		justify-content: center;
	}

	.marks :global(.heart) {
		min-inline-size: var(--touch-target);
		min-block-size: var(--touch-target);
	}

	.verbs {
		display: grid;
		grid-template-columns: repeat(4, minmax(0, 1fr));
		gap: var(--space-1);
	}

	.verbs > :global(*) {
		display: flex;
		min-inline-size: 0;
	}

	.verbs :global(button.btn) {
		flex: 1 1 0;
		flex-direction: column;
		justify-content: flex-start;
		gap: var(--space-1);
		min-inline-size: 0;
		inline-size: 100%;
		block-size: auto;
		min-block-size: var(--touch-target);
		padding: var(--space-2) var(--space-1);
		white-space: normal;
		text-align: center;
		font: var(--text-body-sm);
	}

	.verbs :global(.btn .label) {
		white-space: normal;
	}

	.cells,
	.layouts {
		display: grid;
		grid-template-columns: repeat(4, minmax(0, 1fr));
		gap: var(--space-2);
	}

	.every {
		display: grid;
		grid-column: 1 / -1;
	}

	.every :global(.card) {
		min-block-size: var(--touch-target);
	}

	.thumb {
		display: block;
		inline-size: 100%;
		aspect-ratio: 16 / 9;
		border-radius: var(--radius-sm);
		background: var(--sift-surface-3);
		object-fit: cover;
	}
</style>
