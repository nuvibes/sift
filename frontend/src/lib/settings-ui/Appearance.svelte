<script lang="ts">
	/* The look of the app (background, accent, lettering) and the sidebar. */
	import { onMount, tick } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import {
		Button,
		MoreAbout,
		SectionHeading,
		Select,
		Switch,
		Tooltip
	} from '$lib/components/common';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingRow from './SettingRow.svelte';
	import ThemeChoices from './ThemeChoices.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { appearance, IMPORTING_TILES_KEY, UNITS_KEY } from '$lib/theme/appearance.svelte';
	import { CLOCK_KEY, clock } from '$lib/shell/clock.svelte';
	import { unitSystem } from '$lib/shell/measure';
	import TileMarksPicture from './TileMarksPicture.svelte';
	import { TILE_MARKS } from './TileMarksPicture.search';
	import { COPY } from './Appearance.search';
	import PaneLede from './PaneLede.svelte';
	import { tileMarks } from '$lib/grid/tile-marks.svelte';
	import { RATING_SCALE_KEY } from '$lib/library/rating.svelte';
	import { ACCENT_HEX_KEY, ACCENT_SWATCHES_KEY, theme } from '$lib/theme/theme.svelte';
	import SharingLegend, { TILE_SIZE_NOTE } from '$lib/settings-ui/SharingLegend.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		DEFAULT_RAIL_ORDER,
		navItem,
		RAIL_DIVIDER,
		type NavItem
	} from '$lib/components/shell/nav';
	import { rail } from '$lib/components/shell/rail-state.svelte';
	import {
		measure,
		motion,
		setMotionPreference,
		slide,
		type MotionPreference
	} from '$lib/shell/motion.svelte';

	/* The three answers, and "Same as this device" first because it is the right one for almost
	   everybody: the operating system already carries an accessibility preference and honouring
	   it is not optional. */
	/* Animating FIRST, because it is the default. */
	/* In the words of movement rather than "animation", a word that reads as a kind of file (a
	   GIF, as every screen calls it). */
	const MOTION_OPTIONS = [
		{ value: 'full', label: 'Full motion', note: 'Things slide and fade' },
		{
			value: 'system',
			label: 'Same as this device',
			note: "Uses this device's own motion setting"
		},
		{ value: 'reduce', label: 'Reduced motion', note: 'Things fade, but nothing slides' }
	];
	import { session } from '$lib/shell/session.svelte';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import { GREYED } from '$lib/tips/greyed';

	/* The custom accent's colour has no row of its own: Custom, among the accents, opens its
	   picker. */
	const CUSTOM_ACCENT_IS = 'Choose a color of your own with Custom, among the accent colors.';
	/* The saved colors are listed only once there is one. */
	const NONE_SAVED = "Colors you save with Custom are listed here, and you haven't saved one yet.";
	$effect(() =>
		explainAbsentRows((key) =>
			key === ACCENT_HEX_KEY
				? { because: CUSTOM_ACCENT_IS, near: 'appearance.theme_accent' }
				: key === ACCENT_SWATCHES_KEY
					? { because: NONE_SAVED, near: 'appearance.theme_accent' }
					: null
		)
	);

	/* Every destination, in the order the sidebar is in, with the ones this account is not shown
	   left out, and the rule among them, because it is a position in that order. */
	const rows = $derived(
		rail.order
			.map((id) => (id === RAIL_DIVIDER ? RAIL_DIVIDER : navItem(id)))
			.filter((entry): entry is NavItem | typeof RAIL_DIVIDER => entry !== undefined)
			.filter((entry) => entry === RAIL_DIVIDER || !entry.admin || session.isAdmin)
	);

	const isItem = (entry: NavItem | typeof RAIL_DIVIDER): entry is NavItem => entry !== RAIL_DIVIDER;

	/* The declarations for the two ordinary settings on this pane. */
	const declarations = new SettingsPanel();

	/* Read once here rather than with `{@const}` in the markup: a const tag has to be the
	   immediate child of a block, and these sit inside ordinary sections. */
	/* How many stars a rating is drawn as. On this pane because that is what it is: nothing
	 * about it reaches the server, which stores every rating out of ten whichever is chosen
	 * here. */
	const scaleEntry = $derived(declarations.entry(RATING_SCALE_KEY));

	/* It decides how much of a RECORD is drawn and changes nothing that is stored, so it is a
	   choice about what is on screen like every other one on this pane. */
	const RECORD_FIELDS_KEY = 'records.show_every_field';
	const recordFieldsEntry = $derived(declarations.entry(RECORD_FIELDS_KEY));

	/* Which system a measurement is READ in. */
	const unitsEntry = $derived(declarations.entry(UNITS_KEY));

	const importingTilesEntry = $derived(declarations.entry(IMPORTING_TILES_KEY));

	/* Which clock every time in the app is written on. */
	const clockEntry = $derived(declarations.entry(CLOCK_KEY));

	onMount(() => {
		void appearance.load();
		void theme.load();
		void tileMarks.load();
		void declarations.load();
	});

	/* Through the store: the store holds it, the store writes it, and a refusal puts the control
	   back where it was. */
	async function changeUnits(next: unknown): Promise<void> {
		try {
			await appearance.setUnits(unitSystem(next));
		} catch (error) {
			toasts.show("The units couldn't be saved", { tone: 'error', failure: error });
		}
	}

	/* Rearranging from here as well as from the sidebar itself. */
	let listEl = $state<HTMLElement | null>(null);
	let carrying = $state<string | null>(null);
	let landed = $state<string | null>(null);

	async function rearrange(change: () => void): Promise<void> {
		const before = measure(listEl?.querySelectorAll('li') ?? []);
		change();
		await tick();
		slide(before);
	}

	function onDragStart(event: DragEvent, id: string): void {
		if (!event.dataTransfer) return;
		carrying = id;
		event.dataTransfer.effectAllowed = 'move';
		// Nothing is carried in it: the row being moved is already known, and putting an id on the
		// clipboard would offer it to every other page that accepts a drop.
		event.dataTransfer.setData('text/plain', '');
	}

	function onDragEnd(): void {
		carrying = null;
		landed = null;
	}

	/* On the whole list, and on `dragenter` as well as `dragover`: the rows slide under a still
	   hand, so letting go can find another row or the gap between two, and is refused there unless
	   the last event was cancelled. It only accepts; which place is chosen is `onDragOver`'s. */
	function allowDrop(event: DragEvent): void {
		if (carrying === null) return;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
	}

	/* The rows follow the pointer rather than waiting for the drop, and `landed` is what makes
	   that affordable: `dragover` fires many times a second over the same row, and each one
	   would otherwise re-run the move and start another animation over the top of the last. */
	function onDragOver(event: DragEvent, id: string): void {
		if (carrying === null || carrying === id) return;

		const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
		const side = event.clientY > box.top + box.height / 2 ? 'after' : 'before';
		const at = `${id}:${side}`;
		if (landed === at) return;
		landed = at;

		const moving = carrying;
		void rearrange(() => rail.placeBy(moving, id, side));
	}

	/* The row is already where it is going. This ends the drag, and prevents the browser's own
	   answer to dropped content, which is to navigate. */
	function onDrop(event: DragEvent): void {
		if (carrying === null) return;
		event.preventDefault();
		carrying = null;
		landed = null;
	}

	/** The same thing without a pointer. Held with Alt so the arrows still scroll the page. */
	function onRowKeydown(event: KeyboardEvent, id: string): void {
		const direction = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0;
		if (direction === 0 || !(event.altKey || event.metaKey)) return;
		event.preventDefault();
		void rearrange(() => rail.nudge(id, direction)).then(() => {
			listEl?.querySelector<HTMLElement>(`[data-row="${id}"]`)?.focus();
		});
	}

	/** Whether there is anything for a reset to undo. */
	const arranged = $derived(
		rail.hidden.length > 0 || rail.order.join(',') !== DEFAULT_RAIL_ORDER.join(',')
	);
</script>

<PaneLede text={COPY.lede} />

<section>
	<!-- The three pickers, drawn by the component the first run draws too, so a second screen
	     wanting them reuses one component rather than copying its markup and style. -->
	<div class="themes"><ThemeChoices /></div>

	<!-- How many stars a rating is drawn as. -->
	<section class="block">
		<SectionHeading>Ratings</SectionHeading>

		{#if scaleEntry}
			<SettingRow
				entry={scaleEntry}
				value={declarations.value(RATING_SCALE_KEY)}
				onchange={(next: unknown) => void declarations.save(RATING_SCALE_KEY, String(next))}
			/>
		{/if}
	</section>

	<!-- Every time Sift shows carries its seconds; this chooses the clock they are written on. -->
	<section class="block">
		<SectionHeading>Time</SectionHeading>

		{#if clockEntry}
			<SettingRow
				entry={clockEntry}
				value={clock.hours}
				onchange={(next: unknown) => void declarations.save(CLOCK_KEY, String(next))}
			/>
		{/if}
	</section>

	<!-- Motion. -->
	<section class="block">
		<SectionHeading>Motion</SectionHeading>
		<p class="note">
			Choose how much Sift moves things on screen when they open, close and change. The choice is
			saved in this browser only.
		</p>

		<!-- A settings row like every other control on this pane, not a stacked form field. -->
		<LabelledRow
			label="Movement"
			help={motion.reduced
				? 'Choose Full motion to let panels and menus slide as well as fade.'
				: 'Choose Reduced motion to stop panels and menus sliding, so they only fade.'}
		>
			<Select
				label="Movement"
				value={motion.preference}
				options={MOTION_OPTIONS}
				onValueChange={(next: string) => setMotionPreference(next as MotionPreference)}
			/>
		</LabelledRow>
	</section>

	<!-- A group of choices: its two rows separate by space, with no line between them.
	     DRESSED BY: .choices (LabelledRow draws no line between the rows of a group of choices) -->
	<section class="block choices">
		<SectionHeading>People details</SectionHeading>
		<p class="note">Choose how much of a person's details you see, and how heights are shown.</p>

		{#if recordFieldsEntry}
			<SettingRow
				entry={recordFieldsEntry}
				value={declarations.value(RECORD_FIELDS_KEY)}
				onchange={(next: unknown) => void declarations.save(RECORD_FIELDS_KEY, next === true)}
			/>
		{/if}

		{#if unitsEntry}
			<SettingRow
				entry={unitsEntry}
				value={appearance.units}
				onchange={(next: unknown) => void changeUnits(next)}
			/>
		{/if}
	</section>

	<!--
		WHAT A TILE HAS ON IT, drawn as a tile. Seven marks, each answerable: the badges along the top,
		the heart and the score, the clock, the sharing badge.
	-->
	<section class="block">
		<SectionHeading id="appearance.tile_marks">{TILE_MARKS.name}</SectionHeading>
		<p class="note">
			Select a mark on the picture to choose when the mark appears: always, only when you point at a
			tile, or never. The warning on a file Sift can't reach always appears, so you know that file
			may be missing.
		</p>

		<TileMarksPicture {declarations} />

		<!--
			Admin-only, and a courtesy rather than a control: the server fills the sharing marks for an
			admin and for nobody else, so this explains glyphs a guest never sees. The tile-size note
			is said once: in the legend's fold, or on its own where there is no legend.
		-->
		{#if session.isAdmin}
			<SharingLegend />
		{:else}
			<p class="note">{TILE_SIZE_NOTE}</p>
		{/if}
	</section>

	<section class="block">
		<SectionHeading>Importing</SectionHeading>

		{#if importingTilesEntry}
			<SettingRow
				entry={importingTilesEntry}
				value={declarations.value(IMPORTING_TILES_KEY)}
				onchange={(next: unknown) => void declarations.save(IMPORTING_TILES_KEY, next === true)}
			/>
		{/if}
	</section>

	<section class="block">
		<SectionHeading>Sidebar</SectionHeading>
		<p class="note">
			Choose which pages the sidebar shows, and drag a page by its grip to move the page. Pages
			below the line sit at the bottom of the sidebar.
		</p>
		<MoreAbout
			text="You can also rearrange the sidebar itself. Hold a page down, or right-click the page and choose Edit the sidebar."
		/>
		<p class="note">Saved in this browser only, so each device can have its own arrangement.</p>

		<ul
			class="rows"
			bind:this={listEl}
			ondragenter={allowDrop}
			ondragover={allowDrop}
			ondrop={onDrop}
		>
			{#each rows as entry (isItem(entry) ? entry.id : RAIL_DIVIDER)}
				{#if isItem(entry)}
					<li
						class:carrying={carrying === entry.id}
						ondragover={(event) => onDragOver(event, entry.id)}
					>
						<!-- The handle is what is draggable, not the whole row. -->
						<Tooltip label="Move {entry.label}">
							<Button
								tone="ghost"
								class="handle"
								icon="drag_indicator"
								aria-label="Move {entry.label}"
								data-row={entry.id}
								draggable="true"
								ondragstart={(event) => onDragStart(event, entry.id)}
								ondragend={onDragEnd}
								onkeydown={(event) => onRowKeydown(event, entry.id)}
							/>
						</Tooltip>

						<span class="what">
							<Icon name={entry.icon} size={18} />
							{entry.label}
						</span>
						<!-- Settings has no switch. It is where a hidden row is put back, so hiding it would
						     remove the way to undo hiding it. -->
						{#if entry.fixed}
							<span class="always">Always shown</span>
						{:else}
							<Switch
								checked={rail.shows(entry.id)}
								label="Show {entry.label} in the sidebar"
								onCheckedChange={(on) => (on ? rail.show(entry.id) : rail.hide(entry.id))}
							/>
						{/if}
					</li>
				{:else}
					<!-- The rule, as a row. It cannot be moved and has nothing to switch: it marks where the
					     bottom of the sidebar begins, so what it needs is to be a place a row can be dropped
					     on either side of. -->
					<li class="rule section-label" ondragover={(event) => onDragOver(event, RAIL_DIVIDER)}>
						<span>Bottom of the sidebar</span>
					</li>
				{/if}
			{/each}
		</ul>

		<ActionRow
			id="appearance.sidebar-reset"
			label="Reset the sidebar"
			help="Show every page again, in the order Sift started with."
			action="Reset"
			actionLabel="Reset the sidebar"
			disabled={!arranged}
			why={arranged ? '' : GREYED.sidebarAsStarted}
			onclick={() => rail.reset()}
		/>
	</section>

	<!-- "Open links in" and "Closing the window" are on General: what the application does on
	     this device when you press something is not how it looks. -->
</section>

<style>
	/* No width of its own. A pane carrying a pixel cap of its own would end its rows somewhere
	   different from every other section's. */
	.themes {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	p {
		margin: 0;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.block {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-start: var(--space-8);
	}

	.rows {
		display: flex;
		flex-direction: column;
		margin: 0;
		padding: 0;
		list-style: none;
	}

	/* A hairline between rows and nothing around them: the list is a list, not a boxed table. */
	.rows li {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-block-size: var(--touch-target);
		border-block-end: 1px solid var(--sift-line);
	}

	.rows li:last-child {
		border-block-end: 0;
	}

	/* On a phone the whole row is its switch's press, under the grip (see `LabelledRow`). */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.rows li {
			position: relative;
			isolation: isolate;
		}

		.rows li :global(.switch) {
			position: static;
		}

		.rows li :global(.switch)::before {
			inset: 0;
		}

		.rows :global(.handle) {
			position: relative;
			z-index: 1;
		}
	}

	/* The row being carried. Dimmed rather than taken out: the space it will come back to is
	   what makes the rest of the list readable while it moves. */
	.rows li.carrying {
		opacity: 0.4;
	}

	/* The grip on a sidebar row. */
	.rows :global(.handle) {
		flex: none;
		margin-inline-start: calc(var(--space-2) * -1);
		color: var(--sift-ink-3);
		cursor: grab;
	}

	/* The rule, as a row. A line with a word on it rather than a row with a control, because it
	 * is not a destination: it is the position that says which half of the sidebar everything
	 * after it is in. */
	.rows li.rule {
		min-block-size: var(--control-height);
		border-block-end: 1px solid var(--sift-line-strong);
	}

	.what {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		margin-inline-end: auto;
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.what :global(.icon) {
		color: var(--sift-ink-3);
	}

	.always {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}
</style>
