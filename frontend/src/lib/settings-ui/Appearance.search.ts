// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose how Sift looks, including its colors, fonts and sidebar.'
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: 'Ratings',
		section: 'appearance',
		keywords: 'ratings stars'
	},
	{
		name: 'Time',
		section: 'appearance',
		keywords: 'time clock format 24 hour'
	},
	{
		name: 'Motion',
		section: 'appearance',
		keywords: 'motion animation reduce movement'
	},
	{
		name: 'Movement',
		section: 'appearance',
		keywords: 'movement animation reduce motion'
	},
	{
		name: 'People details',
		section: 'appearance',
		keywords: 'people details record height units'
	},
	{
		name: 'Importing',
		section: 'appearance',
		keywords: 'importing tiles shimmer placeholder new files'
	},
	{
		name: 'Sidebar',
		section: 'appearance',
		keywords: 'sidebar pages order hide rail navigation'
	},
	{
		name: 'Reset the sidebar',
		key: 'appearance.sidebar-reset',
		section: 'appearance',
		keywords: 'reset sidebar default order pages'
	}
];
