<script lang="ts">
	import type { ComponentProps, Snippet } from 'svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import FileVerbs from '$lib/components/common/FileVerbs.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import type { VerbId } from '$lib/grid/verbs';

	interface Props {
		file: ComponentProps<typeof FileVerbs>['items'][number];
		label: string;
		organizing?: ComponentProps<typeof FileVerbs>['organizing'];
		around: ComponentProps<typeof FileVerbs>['around'];
		children: Snippet;
	}

	let { file, label, organizing, around, children }: Props = $props();

	const FINISH_IN_THE_MENU: readonly VerbId[] = ['add', 'rate', 'link', 'save'];
	let filled = $state<Element | null>(null);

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
	.asked,
	.asked > :global(.stage-menu) {
		display: contents;
	}
</style>
