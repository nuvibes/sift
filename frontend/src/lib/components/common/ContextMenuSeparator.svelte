<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ContextMenuSeparator',
		category: 'surface',
		role: 'the line between groups of menu rows',
		basis: 'bits-ui:ContextMenu',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn at the head of every ContextMenuGroup, which the gallery's menus draw; a menu never places it by itself (check_menu_groups.js). */
	import { ContextMenu } from 'bits-ui';
</script>

<ContextMenu.Separator class="menu-separator" />

<style>
	:global(.menu-separator) {
		block-size: var(--hairline);
		margin: var(--space-1) var(--space-2);
		background: var(--sift-line);
	}
</style>
