<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'SuggestInput',
		category: 'control',
		role: 'a text box that suggests while you type and lets what you typed win',
		basis: 'bits-ui:Combobox',
		states: ['empty', 'suggesting', 'typed']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { onMount } from 'svelte';
	import { Combobox } from 'bits-ui';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { suggestionsFor } from '$lib/search/search.svelte';
	import { stage } from '$lib/components/shell/stage.svelte';
	import Scroller from './Scroller.svelte';

	interface Props {
		id?: string;
		describedBy?: string;
		value: string;
		suggests: string;
		placeholder?: string;
		ariaLabel?: string;
		invalid?: boolean;
		takeFocus?: boolean;
		oninput: (typed: string) => void;
		onsubmit?: (typed: string) => void;
		leaveOut?: readonly string[];
	}

	let {
		id,
		describedBy,
		value,
		suggests,
		placeholder,
		ariaLabel,
		invalid = false,
		takeFocus = false,
		oninput,
		onsubmit,
		leaveOut = []
	}: Props = $props();

	let offered = $state<string[]>([]);
	let open = $state(false);
	closesOnBack({ open: () => open, close: () => (open = false) });
	let box = $state<HTMLInputElement | null>(null);
	let navigated = $state(false);

	let generation = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	const DEBOUNCE_MS = 120;

	function ask(typed: string) {
		clearTimeout(timer);
		const mine = ++generation;
		const wanted = typed.trim();
		if (wanted.length < 2) {
			dismiss();
			return;
		}
		timer = setTimeout(async () => {
			try {
				const found = await suggestionsFor(suggests, wanted);
				if (mine !== generation) return;
				const never = new Set(leaveOut.map((one) => one.trim().toLowerCase()));
				offered = found
					.map((one) => one.value)
					.filter((one) => one.toLowerCase() !== wanted.toLowerCase())
					.filter((one) => !never.has(one.trim().toLowerCase()))
					.slice(0, 8);
				open = offered.length > 0;
			} catch {
				if (mine === generation) {
					dismiss();
				}
			}
		}, DEBOUNCE_MS);
	}

	function dismiss() {
		open = false;
		offered = [];
		navigated = false;
	}

	function highlighted(): string | null {
		const named = box?.getAttribute('aria-activedescendant');
		if (!named) return null;
		const row = box?.ownerDocument.getElementById(named);
		return row?.getAttribute('data-value') ?? null;
	}

	function take(one: string) {
		dismiss();
		oninput(one);
		onsubmit?.(one);
		box?.focus();
	}

	onMount(() => {
		if (takeFocus) box?.focus();
		return () => clearTimeout(timer);
	});
</script>

<Combobox.Root
	type="single"
	bind:open
	onOpenChange={(showing: boolean) => {
		if (!showing) dismiss();
	}}
	inputValue={value}
	onValueChange={(picked: string) => {
		if (picked) take(picked);
	}}
>
	<Combobox.Input
		bind:ref={box}
		{id}
		class="ui-combobox-input"
		{placeholder}
		aria-label={ariaLabel}
		aria-describedby={describedBy}
		aria-invalid={invalid || undefined}
		autocomplete="off"
		oninput={(event: Event) => {
			const typed = (event.currentTarget as HTMLInputElement).value;
			navigated = false;
			oninput(typed);
			ask(typed);
		}}
		onkeydown={(event: KeyboardEvent) => {
			if (event.key === 'Escape' && open) {
				/* quirk: The combobox library hears Escape on the document, so a key stopped inside the box never reaches it */
				event.stopPropagation();
				dismiss();
				return;
			}
			if (event.key === 'ArrowDown' || event.key === 'ArrowUp') navigated = true;
			if (event.key === 'Enter') {
				if (event.isComposing) return;
				event.preventDefault();
				const row = navigated && open ? highlighted() : null;
				if (row !== null) {
					take(row);
					return;
				}
				dismiss();
				onsubmit?.(value);
			}
		}}
	/>

	{#if offered.length > 0}
		<Combobox.Portal to={stage.whatFillsTheWindow ?? undefined}>
			<Combobox.Content class="ui-combobox-content" sideOffset={4}>
				<Scroller>
					<Combobox.Viewport>
						{#each offered as one, at (`${at}:${one}`)}
							<Combobox.Item value={one} label={one} class="ui-combobox-item">{one}</Combobox.Item>
						{/each}
					</Combobox.Viewport>
				</Scroller>
			</Combobox.Content>
		</Combobox.Portal>
	{/if}
</Combobox.Root>

<style>
	:global(.ui-combobox-input) {
		padding: var(--space-1) var(--space-2);
		border: 1px solid var(--sift-line-strong);
		border-radius: var(--radius-sm);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		font: var(--text-body);
		transition: background-color var(--dur-instant) var(--ease);
	}

	:global(.ui-combobox-input:hover:not(:focus, :disabled)) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--sift-surface-3));
	}

	:global(.ui-combobox-input:focus-visible) {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	:global(.ui-combobox-content) {
		z-index: var(--z-menu);
		min-inline-size: var(--bits-combobox-anchor-width);
		overflow: hidden;
		max-block-size: min(
			var(--bits-combobox-content-available-height, var(--menu-max-height)),
			var(--menu-max-height)
		);
		padding: var(--space-1);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
		box-shadow: var(--elev-2);
	}

	:global(.ui-combobox-item) {
		display: flex;
		align-items: center;
		padding: var(--menu-row-padding);
		border-radius: var(--menu-row-radius);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		cursor: pointer;
		transition: background var(--dur-instant) var(--ease);
	}

	:global(.ui-combobox-item[data-highlighted]) {
		background: var(--menu-row-highlight);
		color: var(--sift-ink);
	}
</style>
