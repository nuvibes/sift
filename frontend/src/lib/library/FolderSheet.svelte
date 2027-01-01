<script lang="ts" module>
	export interface ChosenFolder {
		path: string;
		outside: boolean;
	}
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import FolderPicker from './FolderPicker.svelte';
	import { Picker, type Scope } from './picker.svelte';
	import type { IconName } from '$lib/design/icons';
	import { GREYED } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		title: string;
		help: string;
		use: string;
		icon?: IconName;
		scope?: Scope;
		onchoose: (chosen: ChosenFolder) => Promise<string | null | void> | string | null | void;
		children?: Snippet<[Picker]>;
	}

	let {
		open = $bindable(false),
		title,
		help,
		use,
		icon = 'check',
		scope = 'granted',
		onchoose,
		children
	}: Props = $props();

	const picker = new Picker();
	const uid = $props.id();
	const listId = `folder-sheet-${uid}`;
	let problem = $state<string | null>(null);
	let busy = $state(false);

	export async function show(): Promise<void> {
		problem = null;
		picker.scope = scope;
		await picker.openForSheet();
		open = true;
	}

	async function take(chosen: ChosenFolder): Promise<void> {
		busy = true;
		problem = null;
		try {
			const refused = await onchoose(chosen);
			if (typeof refused === 'string') problem = refused;
			else open = false;
		} finally {
			busy = false;
		}
	}

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		const chosen = picker.selected;
		if (chosen === null || picker.loading) return;
		void take({ path: chosen.path, outside: picker.scope === 'machine' });
	}
</script>

<Modal bind:open {title}>
	<form class="folder-sheet" onsubmit={submit}>
		<div class="body">
			<FolderPicker
				{picker}
				device
				labelledBy={listId}
				describedBy="{listId}-help"
				explorer={(path) => void take({ path, outside: true })}
			/>
			<p class="help" id="{listId}-help">{help}</p>
			<Problem message={problem} />
			{@render children?.(picker)}
		</div>
		<div class="dialog-actions">
			<Button onclick={() => (open = false)}>Cancel</Button>
			<Hint
				onlyWhy
				heading={use}
				sentence={picker.selected !== null || picker.loading ? '' : GREYED.noFolder}
			>
				<Button
					type="submit"
					tone="primary"
					{icon}
					{busy}
					disabled={busy || picker.loading || picker.selected === null}
				>
					{use}
				</Button>
			</Hint>
		</div>
	</form>
</Modal>

<style>
	.folder-sheet {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		margin-block-start: var(--space-4);
	}

	.body {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.dialog-actions {
		display: flex;
		gap: var(--space-2);
	}

	.dialog-actions > :global(:first-child) {
		margin-inline-start: auto;
	}
</style>
