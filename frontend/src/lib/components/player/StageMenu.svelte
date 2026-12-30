<script lang="ts">
	/*
	 * A right-click on an open file's picture: the rows its tile's own menu holds, in place of the
	 * browser's menu, whose Save knows nothing of a file's GPS location or of who may save.
	 */
	import type { ComponentProps, Snippet } from 'svelte';
	import { ContextMenu, FileVerbs, VerbMenuItems } from '$lib/components/common';
	import type { VerbId } from '$lib/grid/verbs';

	interface Props {
		file: ComponentProps<typeof FileVerbs>['items'][number];
		/** What the menu is about, for a screen reader. */
		label: string;
		organizing?: ComponentProps<typeof FileVerbs>['organizing'];
		around: ComponentProps<typeof FileVerbs>['around'];
		children: Snippet;
	}

	let { file, label, organizing, around, children }: Props = $props();

	/* What is drawn while a stage fills the screen is inside it: the menu goes there, with the rows
	   that finish in the menu, since a sheet would open where nobody sees it. */
	const FINISH_IN_THE_MENU: readonly VerbId[] = ['add', 'rate', 'link', 'save'];
	let filled = $state<Element | null>(null);

	/* Ahead of the menu. A locked file has nothing to offer here. */
	function asked(event: MouseEvent) {
		filled = document.fullscreenElement;
		if (file.concealed) event.stopPropagation();
	}
</script>

<FileVerbs items={[file]} {organizing} {around}>
	{#snippet children(verbs)}
		<!-- svelte-ignore a11y_no_static_element_interactions: it only looks; the menu is the library's. -->
		<div class="asked" oncontextmenucapture={asked}>
			<ContextMenu {label} triggerClass="stage-menu" portalTo={filled}>
				{@render stage()}
				{#snippet items()}
					{@const on = [file.id]}
					{@const all = verbs.menu(on, file.id)}
					<VerbMenuItems
						verbs={filled
							? all.filter((one) => FINISH_IN_THE_MENU.some((id) => id === one.id))
							: all}
						ids={on}
						subjectId={file.id}
					/>
				{/snippet}
			</ContextMenu>
		</div>
	{/snippet}
</FileVerbs>

{#snippet stage()}
	{@render children()}
{/snippet}

<style>
	/* Neither box is laid out: the stage stays the child its own surroundings size. */
	.asked,
	.asked > :global(.stage-menu) {
		display: contents;
	}
</style>
