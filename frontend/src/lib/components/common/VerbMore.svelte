<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'VerbMore',
		category: 'composition',
		role: 'the door at the end of a selection bar, holding the verbs the bar does not name',
		basis: 'composes:MenuButton,VerbMenuItems',
		states: ['closed', 'open']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: both halves of this are already the library one level down: `MenuButton` is
	its DropdownMenu and `VerbMenuItems` its rows; this is the join. */

	/* Everything the bar does not name, one press away: the same rows as the right-click menu.
	   Nothing is drawn when there is nothing behind it. */
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';

	interface Props {
		/** The rest of the bar's verbs: `barShape().rest`, never a list written out by a caller. */
		verbs: readonly Verb[];
		/** What every row here acts on, resolved once by the bar so no two rows can disagree. */
		ids: string[];
		/** How many the bar counts, where two picks can be one file (two Loops of one video). */
		count?: number;
		/** What the bar counts ("file", "person"), so the name says whose bar it is. */
		noun?: string;
		/** Its plural, where an "s" will not do: "person" is the one that needs it. */
		plural?: string;
		/** `barShape().door`: drawn as the main half of the dots, one control with them. */
		door?: Verb | null;
	}

	let { verbs, ids, count = ids.length, noun = 'selection', plural, door = null }: Props = $props();

	/* One plain verb is the press itself on a phone: a sheet of one row is a press more. */
	const only = $derived(
		phoneWidth.yes && verbs.length === 1 && verbs[0].run !== undefined ? verbs : null
	);

	/* Counted, as the bar's own count is: one or none is "this". */
	const label = $derived(
		count > 1
			? `More for ${count.toLocaleString()} ${plural ?? `${noun}s`}`
			: `More for this ${noun}`
	);
</script>

{#if door && verbs.length > 0}
	<SplitButton
		icon={door.icon}
		trailingIcon="more_vert"
		trailingLabel={label}
		leadMenuLabel={door.label}
	>
		{door.label}
		{#snippet leadMenu()}
			<VerbMenuItems verbs={door.children ?? []} {ids} />
		{/snippet}
		{#snippet menu()}
			<VerbMenuItems {verbs} {ids} />
		{/snippet}
	</SplitButton>
{:else if door}
	<!-- Nothing behind the dots: the door is a press of its own. -->
	<VerbButtons verbs={[door]} {ids} />
{:else if only}
	<VerbButtons verbs={only} {ids} />
{:else if verbs.length > 0}
	{#if phoneWidth.yes}
		<!-- At a phone's width the door is the bar's fifth worded column. -->
		<MenuButton {label}>
			{#snippet trigger({ props })}
				<button {...props} type="button" aria-label={label}>
					<Icon name="more_vert" size={18} />
					More
				</button>
			{/snippet}
			<VerbMenuItems {verbs} {ids} />
		</MenuButton>
	{:else}
		<MenuButton {label}>
			<VerbMenuItems {verbs} {ids} />
		</MenuButton>
	{/if}
{/if}
