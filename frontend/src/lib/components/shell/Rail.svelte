<script lang="ts">
	/* NOT ON THE GALLERY: the sidebar is a singleton the layout already renders, and it reads the current
	   address to say where you are. A second live one on the gallery would be the app drawn twice:
	   a copy that can drift from the real one and is looked at instead of it. The place to review
	   the shell is the shell. */

	import { Button, Scroller, Separator, TargetEdge } from '$lib/components/common';
	import { carriesALink, readLink } from '$lib/components/common/drag-assign.svelte';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { capture } from '$lib/capture/capture.svelte';
	import { tick } from 'svelte';
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import Logo from '$lib/components/Logo.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { measure, move, slide } from '$lib/shell/motion.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { openSettingsInstead } from '$lib/settings-ui/settings-view';
	import { rail, type RailRegion } from './rail-state.svelte';
	import { isActive, navItem, RAIL_DIVIDER, type NavItem } from './nav';
	import { DESK_WIDTH } from '$lib/components/common/phone-width.svelte';
	import {
		currentTurboMode,
		TURBO_MODE_COPY,
		turboModeHeading,
		turboModeTip,
		leafDimmed,
		pressTurboMode
	} from './turbo-mode';
	import { GREYED } from '$lib/tips/greyed';

	/* Watched in script, not a media query: the markup changes too (the mark for the wordmark). */
	const NARROW_RAIL = `${DESK_WIDTH} and (max-width: 1023px)`;

	let narrow = $state(false);
	if (typeof matchMedia === 'function') {
		const media = matchMedia(NARROW_RAIL);
		narrow = media.matches;
		media.addEventListener('change', (event) => (narrow = event.matches));
	}

	/** Narrow for either reason. The button wins upwards; the window wins downwards. */
	const tight = $derived(narrow || rail.collapsed);
	const pathname = $derived(page.url.pathname);

	/* One turning signal, on the gear, for queued work that is not a download. */
	const settingsWorking = $derived(imports.working > 0);

	/* The leaf or the bolt above the rule, or neither. See `turbo-mode.ts`. */
	const turboMode = $derived(currentTurboMode(session.isAdmin));
	let pressing = false; // One press at a time; not `disabled`, which dims it like other programs' leaf.

	async function press(): Promise<void> {
		if (pressing) return;
		pressing = true;
		try {
			await pressTurboMode(turboMode !== 'full');
		} finally {
			pressing = false;
		}
	}

	/* The dot in words, appended to the Downloads label for a screen reader. */
	const DOWNLOAD_STATUS_LABEL = {
		none: '',
		success: ', a download finished',
		error: ', a download failed'
	} as const;

	/* What is drawn, in the arranged order; hiding admin rows only avoids offering a door. */
	const drawn = $derived(
		rail.order
			.filter((id) => id === RAIL_DIVIDER || rail.shows(id))
			.map((id) => (id === RAIL_DIVIDER ? RAIL_DIVIDER : navItem(id)))
			.filter((entry): entry is NavItem | typeof RAIL_DIVIDER => entry !== undefined)
			.filter((entry) => entry === RAIL_DIVIDER || !entry.admin || session.isAdmin)
	);

	const split = $derived(drawn.indexOf(RAIL_DIVIDER));
	const isItem = (entry: NavItem | typeof RAIL_DIVIDER): entry is NavItem => entry !== RAIL_DIVIDER;
	const above = $derived(drawn.slice(0, split === -1 ? drawn.length : split).filter(isItem));
	const below = $derived(split === -1 ? [] : drawn.slice(split + 1).filter(isItem));

	/* The rail carries destinations only; saved searches live on the filter bar. */

	let railEl = $state<HTMLElement | null>(null);

	/* Whether a reflow runs: a slide begun mid-slide misplaces the rows it measures. */
	let reflowing = false;

	async function rearrange(change: () => void): Promise<void> {
		/* Already animating: make the move, skip the animation, so the arrangement keeps following
		 * the pointer while slides never overlap. */
		if (reflowing) {
			change();
			return;
		}
		reflowing = true;
		const rows = railEl?.querySelectorAll('.row') ?? [];

		// Where the rows are before the change, the "from" of the slide.
		const before = measure(rows);
		change();
		await tick();
		slide(before);
		// Held for the slide's pace, since `slide` animates many rows with nothing single to await.
		setTimeout(() => (reflowing = false), REFLOW_MS);
	}

	/* The mode's controls arriving, so they read as a mode starting rather than a redraw. */
	function pop(element: Element): void {
		void move(element, { opacity: [0, 1], scale: [0.6, 1] }, { pace: 'fast', spring: true });
	}

	/** How long a reflow is left alone for, matching the pace `slide` runs at. */
	const REFLOW_MS = 180;

	/** Which row is being dragged, while one is. */
	let carrying = $state<string | null>(null);

	function startEditing(): void {
		// Held first: Cancel means "as it was when I started".
		rail.hold();
		rail.editing = true;
	}

	/** Put the rail back as it was when arranging started, and leave the mode. */
	function cancelEditing(): void {
		rail.revert();
		rail.editing = false;
		carrying = null;
		heldOpen = false;
	}

	function stopEditing(): void {
		rail.settle();
		rail.editing = false;
		carrying = null;
		// Or a hold that ended elsewhere would swallow the next ordinary click.
		heldOpen = false;
	}

	/* Leaving the screen leaves the mode, or the rail's rows would stop clicking behind it. */
	$effect(() => {
		void pathname;
		stopEditing();
	});

	/* How long a press lasts before it means "pick this up": past a drifting click, short of hidden. */
	const HOLD_MS = 450;

	let holdTimer: ReturnType<typeof setTimeout> | undefined;
	/* The click that ends a hold must not navigate. */
	let heldOpen = false;

	function pressStart(event: PointerEvent): void {
		// Only a mouse. A touch hold is the gesture that opens the menu, which is where Edit the
		// sidebar is; two things watching the same hold would fight over it.
		if (event.pointerType !== 'mouse' || rail.editing) return;
		clearTimeout(holdTimer);
		holdTimer = setTimeout(() => {
			heldOpen = true;
			startEditing();
		}, HOLD_MS);
	}

	function pressEnd(): void {
		clearTimeout(holdTimer);
	}

	$effect(() => () => clearTimeout(holdTimer));

	function onRowClick(event: MouseEvent, item: NavItem): void {
		if (heldOpen) {
			// The click that ended the hold, swallowed once here.
			heldOpen = false;
			event.preventDefault();
			return;
		}
		if (rail.editing) {
			event.preventDefault();
			return;
		}
		if (item.panel) openSettingsInstead(event);
	}

	function onRowKeydown(event: KeyboardEvent, item: NavItem): void {
		if (!rail.editing) return;

		if (event.key === 'Escape') {
			event.preventDefault();
			stopEditing();
			return;
		}

		const direction = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0;
		if (direction === 0) return;

		/* The row travels with the focus, found again by id: a row crossing the rule is rebuilt in
		 * the other loop, and focusing the detached old element would send focus to the body. */
		event.preventDefault();
		void rearrange(() => rail.nudge(item.id, direction)).then(() => {
			railEl?.querySelector<HTMLElement>(`[data-rail-row="${item.id}"]`)?.focus();
		});
	}

	function onDragStart(event: DragEvent, item: NavItem): void {
		if (!rail.editing || !event.dataTransfer) return;
		carrying = item.id;
		// A fresh grip decides nothing yet.
		decidedAt = null;
		event.dataTransfer.effectAllowed = 'move';
		// Nothing is carried in it: an id on the clipboard would be offered to other pages.
		event.dataTransfer.setData('text/plain', '');
	}

	function onDragEnd(): void {
		carrying = null;
		landed = null;
		decidedAt = null;
		pendingRegion = null;
		overZone = null;
	}

	/* On `dragenter` as well as `dragover`: letting go as another element comes under the pointer,
	 * which the rows moving can do to a still hand, is decided on the first alone. It only accepts:
	 * a gap sliding past must not send the row to the end of the half, so what was shown lands. */
	function allowDrop(event: DragEvent): void {
		if (carrying === null) return;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
	}

	/* Rows move during the drag, so letting go confirms; `landed` stops a repeat re-animating. */
	let landed = $state<string | null>(null);

	/* A landing answers only a hand that has moved `TRAVEL`, since moving rows move the target. */
	let decidedAt: number | null = null;

	const TRAVEL = 16;

	/** Whether the pointer has moved far enough since the last landing for this to be a new one. */
	function handMoved(y: number): boolean {
		return decidedAt === null || Math.abs(y - decidedAt) >= TRAVEL;
	}

	/* A link from another tab held over a destination row; never the rail's own reorder drag. */
	let takingALink = $state<string | null>(null);

	/* The two rail rows that are DESTINATIONS for an admin: Favorites files the fetch under the
	   heart; Downloads is the window's plain fetch. A guest's drop is the window's, which says so. */
	const TAKES_A_LINK: ReadonlySet<string> = new Set(['favorites', 'downloads']);

	function takesALink(item: NavItem, event: DragEvent): boolean {
		return session.isAdmin && TAKES_A_LINK.has(item.id) && carriesALink(event);
	}

	/* Both ends of a link over a destination cancel: the drop is decided on the last `dragover`. */
	function linkOver(event: DragEvent, item: NavItem): boolean {
		if (!takesALink(item, event)) return false;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'link';
		takingALink = item.id;
		return true;
	}

	/* Leaving the row, not crossing onto its own glyph or label. */
	function linkOut(event: DragEvent, item: NavItem) {
		if (takingALink !== item.id) return;
		const entering = event.relatedTarget;
		const row = event.currentTarget;
		if (row instanceof Node && entering instanceof Node && row.contains(entering)) return;
		takingALink = null;
	}

	function dragOverRow(event: DragEvent, item: NavItem): void {
		/* A link from outside first, as in `endDrop`: the two cannot both be true. */
		if (linkOver(event, item)) return;
		allowDrop(event);
		if (carrying === null) return;

		/* Stopped here, always, including over the row being carried, or the region's handler
		 * underneath would send the row to the end of the half on any pass over a row. */
		event.stopPropagation();
		/* Over a row, so any armed zone landing is cleared, or a drop aimed at a row would apply it. */
		pendingRegion = null;
		overZone = null;
		if (carrying === item.id) return;

		/* A dead band around the middle, so a reflow under the pointer cannot flip it back. */
		const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
		const middle = box.top + box.height / 2;
		const band = box.height * 0.25;
		if (Math.abs(event.clientY - middle) < band) return;

		const side = event.clientY > middle ? 'after' : 'before';

		/* Nothing to do when the landing is where the row already is: the seam between two rows is
		 * one place with two spellings. Asked of the arrangement. */
		if (!rail.wouldMove(carrying, item.id, side)) return;

		const at = `${item.id}:${side}`;
		if (landed === at) return;
		if (!handMoved(event.clientY)) return;
		landed = at;
		decidedAt = event.clientY;

		const moving = carrying;
		void rearrange(() => rail.placeBy(moving, item.id, side));
	}

	/* Which zone the pointer is over, or null, drawn grown and outlined so the landing is seen. */
	let overZone = $state<RailRegion | null>(null);

	/* A zone landing lights up while dragging and applies on release, or the zone moves. */
	let pendingRegion: RailRegion | null = null;

	/* Every pixel of the rail is in exactly one of three bands, so no drop is refused. */
	function regionAt(y: number): RailRegion | null {
		const band = railEl?.querySelector('.zone.between');
		if (!band) return null;
		const box = band.getBoundingClientRect();
		if (y < box.top) return 'above';
		if (y > box.bottom) return 'below';
		return 'middle';
	}

	function dragOverRail(event: DragEvent): void {
		allowDrop(event);
		if (carrying === null) return;
		const region = regionAt(event.clientY);
		if (region === null) return;
		overZone = region;
		pendingRegion = region;
		landed = `region:${region}`;
	}

	/** The pointer has left the rail altogether, so nothing should still look like a destination. */
	function leaveRail(event: DragEvent): void {
		// Told by where the pointer went: it leaves from a row or a half, never from the rail itself.
		const entering = event.relatedTarget;
		if (entering instanceof Node && railEl?.contains(entering)) return;
		overZone = null;
	}

	/* Letting go: a zone landing is made only here. An unconsumed drop navigates. */
	function endDrop(event: DragEvent, item?: NavItem): void {
		/* A link from outside, before the reorder half, which returns early with nothing carried. */
		takingALink = null;
		if (item && takesALink(item, event)) {
			const url = readLink(event);
			if (url) {
				event.preventDefault();
				event.stopPropagation();
				/* Favorites AIMS the fetch; Downloads is the window's own plain fetch, one path. */
				if (item.id === 'favorites') void fetchOnto(url, 'favorite', null, 'Favorites');
				else void capture.handleDrop(event.dataTransfer as DataTransfer);
			}
			return;
		}
		if (carrying === null) return;
		event.preventDefault();
		event.stopPropagation();

		if (pendingRegion !== null) {
			const moving = carrying;
			const region = pendingRegion;
			void rearrange(() => rail.placeInRegion(moving, region));
		}

		carrying = null;
		landed = null;
		decidedAt = null;
		pendingRegion = null;
		overZone = null;
	}
</script>

{#snippet navLink(item: NavItem)}
	{@const active = isActive(item.href, pathname)}
	{@const isDownloads = item.id === 'downloads'}
	{@const downloadStatus = isDownloads ? imports.downloadStatus : 'none'}
	{@const downloadsActive = isDownloads && imports.downloading > 0}
	{@const cookiesWanted = isDownloads ? imports.cookiesWanted : 0}
	{@const turning = item.id === 'settings' && settingsWorking}
	{#snippet link()}
		<a
			href={item.href}
			class="item"
			class:active
			aria-current={active ? 'page' : undefined}
			data-rail-row={item.id}
			data-tip="rail-{item.id}"
			aria-label={isDownloads
				? `${item.label}${downloadsActive ? ', downloading' : ''}${DOWNLOAD_STATUS_LABEL[downloadStatus]}${
						cookiesWanted > 0 ? `, ${cookiesWanted} waiting for cookies` : ''
					}`
				: item.label}
			draggable={rail.editing}
			onclick={(event) => onRowClick(event, item)}
			onkeydown={(event) => onRowKeydown(event, item)}
			onpointerdown={pressStart}
			onpointerup={pressEnd}
			onpointerleave={pressEnd}
			onpointercancel={pressEnd}
			ondragstart={(event) => onDragStart(event, item)}
			ondragend={onDragEnd}
		>
			<!-- Settings turns the gear for background work; Downloads says an unseen outcome
			and the Sites waiting for cookies. -->
			<span class="glyph" class:working={turning}>
				<Icon name={item.icon} filled={active} size={20} />
				<!-- The Downloads status light until the screen is opened; the label carries it in words. -->
				{#if downloadStatus !== 'none'}
					<span class="status status-{downloadStatus}" aria-hidden="true"></span>
				{/if}
			</span>
			<span class="label">{item.label}</span>
			<!-- The count after the label, absent from the icons-only rail where it would be crushed;
			     the label carries it at every width. -->
			{#if cookiesWanted > 0 && !tight}
				<span class="wanted" aria-hidden="true">{cookiesWanted}</span>
			{/if}
		</a>
	{/snippet}

	<!--
		One row: the link, and while arranging, the control that puts it away, a sibling since a
		button inside an anchor leaves the browser to pick which one works.
	-->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="row"
		class:carrying={carrying === item.id}
		class:taking={takingALink === item.id}
		data-drop-zone={session.isAdmin && TAKES_A_LINK.has(item.id) ? 'link' : undefined}
		ondragover={(event) => dragOverRow(event, item)}
		ondragenter={(event) => void linkOver(event, item)}
		ondragleave={(event) => linkOut(event, item)}
		ondrop={(event) => endDrop(event, item)}
	>
		{#if takingALink === item.id}
			<TargetEdge radius="md" layer={1} />
		{/if}
		<ContextMenu label="{item.label} row" triggerClass="trigger">
			{#snippet items()}
				<!-- What this destination offers (`nav.ts`), first; the arranging below is the same on
				     every row. -->
				{#if item.verbs}
					<ContextMenuGroup>
						<VerbMenuItems verbs={item.verbs(imports)} ids={[]} />
					</ContextMenuGroup>
				{/if}
				<!-- Arranging, for anybody not holding a mouse button: Move up and Move down work without
				     entering the mode. A sequence, not alphabetical. -->
				<ContextMenuGroup>
					{#if rail.editing}
						<ContextMenuItem label="Done" icon="check" onselect={stopEditing} />
					{:else}
						<ContextMenuItem
							label="Edit the sidebar"
							icon="drag_indicator"
							onselect={startEditing}
						/>
					{/if}
					<ContextMenuItem
						label="Move up"
						icon="arrow_upward"
						onselect={() => void rearrange(() => rail.nudge(item.id, -1))}
					/>
					<ContextMenuItem
						label="Move down"
						icon="arrow_downward"
						onselect={() => void rearrange(() => rail.nudge(item.id, 1))}
					/>
					<!-- Settings is refused rather than absent, so the menu keeps its shape. -->
					<ContextMenuItem
						label="Hide"
						icon="visibility_off"
						disabled={item.fixed}
						why={item.fixed ? GREYED.settingsStays : ''}
						onselect={() => void rearrange(() => rail.hide(item.id))}
					/>
				</ContextMenuGroup>
			{/snippet}

			{#if rail.iconsOnly && !rail.editing}
				<!-- A tooltip only while the label is off screen, and not while arranging. -->
				<Tooltip label={item.label} placement="right" stretch>
					{@render link()}
				</Tooltip>
			{:else}
				{@render link()}
			{/if}
		</ContextMenu>

		{#if rail.editing && !item.fixed}
			<span class="put-away-at">
				<Tooltip label="Hide {item.label}">
					<Button
						tone="ghost"
						shape="circle"
						class="put-away"
						icon="close"
						aria-label="Hide {item.label}"
						onclick={() => void rearrange(() => rail.hide(item.id))}
						{@attach pop}
					/>
				</Tooltip>
			</span>
		{/if}
	</div>
{/snippet}

<nav
	id="main-rail"
	class="rail"
	class:collapsed={tight}
	class:editing={rail.editing}
	class:carrying={carrying !== null}
	aria-label="Main"
	bind:this={railEl}
	ondragenter={allowDrop}
	ondragover={dragOverRail}
	ondragleave={leaveRail}
	ondrop={endDrop}
>
	<!-- The whole body scrolls, so the "you are here" marker in the padding is not clipped. -->
	<Scroller fill>
		<div class="rail-body">
			<!-- The brand, which is also the way home: the mark alone when narrow, since the lockup at
			     64px is illegible, and a link at every width. -->
			<a href="/browse" class="brand" aria-label="Sift, home">
				<Logo variant={tight ? 'mark' : 'lockup'} height={tight ? 30 : 48} />
			</a>

			<!-- The empty space in a region takes a drop too, so an emptied region can be refilled. -->
			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div class="group" class:zoned={rail.editing} class:over={overZone === 'above'}>
				{#each above as item (item.id)}
					{@render navLink(item)}
				{/each}
			</div>

			<!-- The band between the two halves, while arranging: a drop here lands first below the
			     rule, which no row a few pixels tall could be aimed at for. -->
			{#if rail.editing}
				<!-- svelte-ignore a11y_no_static_element_interactions -->
				<div class="zone between" class:over={overZone === 'middle'}></div>
			{/if}

			<!-- The bottom of the rail, and the rule above it: a position in the arrangement, not a wall. -->
			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div class="group footer" class:zoned={rail.editing} class:over={overZone === 'below'}>
				<!-- The leaf in eco mode, the bolt for turbo mode (`turbo-mode.ts`); not while arranging. Its
				     room is there before it is, so no row moves as it comes and goes. -->
				{#if session.isAdmin && !rail.editing}
					<div class="turbo-mode">
						{#if turboMode !== null}
							<Hint
								heading={turboModeHeading(turboMode)}
								sentence={turboModeTip(turboMode)}
								placement="right"
							>
								<Button
									tone="ghost"
									shape="circle"
									class={leafDimmed(turboMode) ? 'rail-turbo-mode dimmed' : 'rail-turbo-mode'}
									icon={turboMode === 'full' ? 'bolt_boost' : 'energy_savings_leaf'}
									iconSize={20}
									iconFilled
									aria-label={TURBO_MODE_COPY.name}
									pressed={turboMode === 'full'}
									onclick={() => void press()}
								/>
							</Hint>
						{/if}
					</div>
				{/if}
				<Separator class="rail-rule" />
				{#each below as item (item.id)}
					{@render navLink(item)}
				{/each}

				{#if rail.editing}
					<!-- Two ways out: Done keeps what was moved; Cancel puts the rail back as it began. -->
					<Button class="cancel" onclick={cancelEditing}>Cancel</Button>
					<Button tone="primary" class="done" onclick={stopEditing} {@attach pop}>Done</Button>
				{/if}
			</div>
		</div>
	</Scroller>
</nav>

<style>
	/* Turning while there is work, still while there is not. */
	.glyph {
		display: grid;
		place-items: center;
		position: relative;
	}

	/* The Downloads light, cut into the glyph's corner by a ring in the rail's ground. */
	.status {
		position: absolute;
		inset-block-start: -2px;
		inset-inline-end: -2px;
		inline-size: var(--space-2);
		block-size: var(--space-2);
		border-radius: var(--radius-full);
		border: 1.5px solid var(--sift-surface-1);
		box-sizing: content-box;
	}

	/* The one number here about something wrong, so the warning colour; tabular, since it changes. */
	.wanted {
		margin-inline-start: auto;
		color: var(--sift-warn);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.status-success {
		background: var(--sift-ok);
	}

	.status-error {
		background: var(--sift-bad);
	}

	/* Fixed colours, not the accent a person may have recoloured: the leaf green, the bolt yellow. */
	.turbo-mode {
		display: flex;
		/* No inline padding: the button is a row's glyph cell wide, so the centres line up. */
		padding-block-end: var(--space-2);
		min-block-size: calc(var(--control-height) + var(--space-2));
	}

	.rail.collapsed .turbo-mode {
		justify-content: center;
	}

	.turbo-mode :global(.btn.ghost.rail-turbo-mode),
	.turbo-mode :global(.btn.ghost.rail-turbo-mode:hover:not(:disabled)) {
		color: var(--sift-ok);
	}

	.turbo-mode :global(.btn.ghost.rail-turbo-mode.dimmed .icon) {
		opacity: var(--disabled-opacity);
	}

	/* Pressed keeps the ghost's bare ground, so the circle shows only under the pointer. */
	.turbo-mode :global(.btn.ghost.rail-turbo-mode[aria-pressed='true']),
	.turbo-mode :global(.btn.ghost.rail-turbo-mode[aria-pressed='true']:hover:not(:disabled)) {
		--btn-ground: transparent;
		color: var(--sift-warn);
	}

	.glyph.working {
		animation: turn var(--dur-loop) linear infinite;
	}

	/* Somebody who has asked for less movement gets the fact without the motion. */
	:global(:root[data-motion='reduce']) .glyph.working {
		animation: none;
		color: var(--sift-accent-text);
	}

	/* The rail is the grid cell; the body inside the scroller holds the padding and the halves. */
	.rail {
		grid-area: rail;
		width: var(--rail-width);
		/* The widest movement in the shell, so slow enough to read as one thing sliding. */
		transition: width var(--dur-slow) var(--ease);
		/* Re-stated here, since a modal's inert guard is inherited down through the scroll region. */
		pointer-events: auto;
		/* No background and no border: the gap to the inset content card is the separation. */
		min-block-size: 100%;
		/* The scroller inside is `block-size: 100%`, which needs a definite height to resolve. */
		block-size: 100%;
	}

	.rail-body {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		padding: var(--space-3) var(--space-3) 0;
		/* Fill the scroller's content box and never give that height back, or it never scrolls. */
		flex: 1 0 auto;
	}

	/* The room under the last row, taken only where the rows leave it, so it alone never scrolls
	   the rail. It fills before the upper group grows; the column's gap is the rest of it. */
	.rail-body::after {
		content: '';
		flex: 1000 0 0;
		max-block-size: calc(var(--space-3) - var(--space-1));
		overflow: hidden;
	}

	:global(:root[data-motion='reduce']) .rail {
		transition: none;
	}

	.brand {
		display: flex;
		align-items: center;
		padding-inline: var(--space-2);
		margin-bottom: var(--space-2);
		flex: none;
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
	}

	/* The top half takes the empty space, so the gap belongs to its drop handler. */
	.group:not(.footer) {
		/* GROW, NEVER SHRINK: shrinking would absorb the shortfall here, and the scroller around it
		   would never have anything to scroll, leaving the rows stacked on one another. */
		flex: 1 0 auto;
	}

	.footer {
		flex: none;
		padding-top: var(--space-3);
	}

	/* A drop zone, only while arranging; nothing changes size with a row in the air. */
	.zone,
	.group.zoned {
		border: 1px dashed var(--sift-line);
		border-radius: var(--radius-md);
		padding: var(--space-2);
		/* Its padding goes into the rail's own, so a label stays clear of its Hide button. */
		margin-inline: calc(var(--space-2) * -1);
		transition:
			border-color var(--dur-fast) var(--ease),
			background-color var(--dur-fast) var(--ease),
			scale var(--dur-fast) var(--ease);
	}

	.zone.over,
	.group.zoned.over {
		border-color: var(--sift-accent);
		border-style: solid;
		background-color: color-mix(in oklab, var(--sift-accent) 12%, transparent);
	}

	/* The band between the halves holds nothing, so its size is its own, and fixed. */
	.zone.between {
		flex: none;
		/* Tall enough to aim at: a smaller band can be crossed between two `dragover` events. */
		block-size: var(--space-10);
		margin-block: var(--space-1);
		transition:
			border-color var(--dur-fast) var(--ease),
			background-color var(--dur-fast) var(--ease),
			scale var(--dur-fast) var(--ease);
	}

	/* The band grows, scaled rather than resized, so it is not missed and moves nothing. */
	.zone.between.over {
		scale: 1.02 1.15;
	}

	/* Somebody who has asked for less movement gets the colour and not the growth. */
	:global(:root[data-motion='reduce']) .zone.between.over {
		scale: none;
	}

	/* Beside Done and quieter (`secondary`): two primary buttons side by side is a coin toss. */
	.rail.editing :global(.cancel) {
		inline-size: 100%;
		margin-block-end: var(--space-2);
	}

	/* The rule's place in the column is the rail's; the line is the shared Separator's. */
	.group :global(.rail-rule) {
		inline-size: auto;
		margin: var(--space-3) var(--space-2);
		background: var(--sidebar-border);
	}

	/* The row stretches, and so does the menu's wrapper, or only the words would be clickable. */
	.row {
		position: relative;
		display: flex;
		width: 100%;
		/* A destination is a whole row or not drawn, never squashed by the column. */
		flex: none;
	}

	.row :global(.trigger) {
		width: 100%;
	}

	.item {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		/* Fill the row, so the empty space after a short label answers too. */
		width: 100%;
		height: var(--rail-row);
		padding-inline: var(--space-2);
		border-radius: var(--radius-md);
		color: var(--sidebar-foreground);
		text-decoration: none;
		font: var(--text-body);
		white-space: nowrap;
		/* A row is held down to rearrange the rail, and a held press must not select its label. */
		user-select: none;
		position: relative;
		transition:
			background-color var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	.item:hover {
		background: var(--accent);
		color: var(--accent-foreground);
	}

	.item.active {
		background: var(--sidebar-accent);
		color: var(--sidebar-accent-foreground);
	}

	/* The marker for where you are, half the rail's padding out: in the gutter, inside the rail. */
	.item.active::before {
		content: '';
		position: absolute;
		left: calc(var(--space-2) * -1);
		top: 50%;
		translate: 0 -50%;
		width: var(--marker-bar-width);
		height: var(--space-5);
		border-radius: var(--radius-sm);
		background: var(--sidebar-primary);
	}

	/* Arranging: the rows wiggle, and the hide buttons say it again without motion. */
	.rail.editing .item {
		cursor: grab;
	}

	/* Fast, a degree or so, linear, with a shift on its own period so no two rows align. */
	.rail.editing .row {
		animation:
			wiggle-turn var(--dur-wiggle) linear infinite,
			wiggle-shift var(--dur-jostle) linear infinite;
	}

	/* Every row a different distance into both cycles (negative delays), so the rail never leans in
	 * a pattern. */
	.rail.editing .row:nth-child(3n + 1) {
		animation-delay: calc(var(--dur-wiggle) * -0.31), calc(var(--dur-jostle) * -0.57);
	}

	.rail.editing .row:nth-child(3n + 2) {
		animation-delay: calc(var(--dur-wiggle) * -0.65), calc(var(--dur-jostle) * -0.14);
	}

	.rail.editing .row:nth-child(3n) {
		animation-delay: calc(var(--dur-wiggle) * -0.15), calc(var(--dur-jostle) * -0.78);
	}

	/* Nothing wiggles while a row is dragged: the reflow's slide animates the same properties. */
	.rail.editing.carrying .row {
		animation: none;
	}

	:global(:root[data-motion='reduce']) .rail.editing .row {
		animation: none;
	}

	/* The row being carried, dimmed: the space it will return to shows where it is dropping. */
	.row.carrying {
		opacity: 0.4;
	}

	/* A link held over a destination: the window-wide offer at one row's size (`TargetEdge`). */
	.row.taking {
		border-radius: var(--radius-md);
		background: var(--sift-accent-wash);
	}

	/* `:global`, since the class lands on an element compiled in `Button`'s file. */
	.row .put-away-at {
		position: absolute;
		inset-block-start: -2px;
		inset-inline-end: -2px;
	}

	.row :global(.put-away) {
		inline-size: var(--space-5);
		block-size: var(--space-5);
		/* A ring in the sidebar's colour, so the cross sits ON the row. */
		border: 1.5px solid var(--sidebar);
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

	.row :global(.put-away:hover) {
		background: var(--sift-bad);
		color: var(--destructive-foreground);
	}

	/* The way out of rearranging: the full width of the rail. */
	.rail :global(.done) {
		inline-size: 100%;
		block-size: var(--rail-row);
		margin-block-start: var(--space-2);
	}

	/* No rail on a phone; the tabs take over. Here, since a component's scoped style outranks a
	   :global() rule aimed at it from outside. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.rail {
			display: none;
		}
	}

	/* Icons only, reached by the button and the narrow window (`NARROW_RAIL`). */
	.rail.collapsed {
		width: var(--rail-width-collapsed);
	}

	/* On the body rather than the rail: the body is the flex column. */
	.rail.collapsed .rail-body {
		align-items: center;
	}

	.rail.collapsed .label {
		display: none;
	}

	.rail.collapsed .item {
		justify-content: center;
		width: var(--space-10);
		padding-inline: 0;
	}

	.rail.collapsed .row,
	.rail.collapsed .row :global(.trigger),
	.rail.collapsed :global(.done),
	.rail.collapsed :global(.cancel) {
		width: var(--space-10);
	}

	.rail.collapsed .brand {
		padding-inline: 0;
	}
</style>
