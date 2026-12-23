# 6. Track shortcode occurrences and resolution status

Date: 2026-12-23

## Status

Accepted

## Context

Since [1. Compose referenced objects into content dynamically (Shortcodes)](0001-compose-referenced-objects-into-content-dynamically-shortcodes.md), it is decided that references to other objects will be stored as shortcodes and only resolved when the content is requested.
To ensure the quality of published content, broken references (shortcodes) have to be counted and listed per region (dashboard, broken links view, region condition).

## Possible solutions

1. **Reuse linkcheck** by emitting placeholder urls for shortcodes. Linkcheck identifies a target by its url string, but whether a shortcode resolves depends on the language of the content containing it. Its link replacement would operate on the placeholder urls, and linkcheck is one of the least trusted parts of the CMS.
2. **Track only where shortcodes occur and resolve them on demand.** Always up to date, but resolving all shortcodes of a large region on every request is too slow. Computing the status in SQL instead would duplicate the resolution logic, which then drifts from what is actually delivered.
3. **Track where shortcodes occur and cache the result of resolving them**, in tables of our own.

## Decision

Option 3, with two tables:

```mermaid
erDiagram
    ShortcodeOccurrence }o..|| Translation : source
    ShortcodeOccurrence }o--|| Region : region
    ShortcodeOccurrence }o--|| ShortcodeTarget : target
    ShortcodeTarget }o..o| ReferencedObject : object
    ShortcodeTarget }o--|| Language : language
    ShortcodeTarget }o--o| Region : region

    ShortcodeOccurrence {
        text shortcode
    }
    ShortcodeTarget {
        string status
        text message
        datetime last_resolved
    }
```

Dashed lines are generic relations without a foreign key.

- `ShortcodeOccurrence`: one row per shortcode contained in the content of a translation. It stores the region of its source, because every view is scoped to a region.
- `ShortcodeTarget`: one row per referenced object and language, shared by all occurrences referencing it. It caches the status of resolving the object in that language, and the region of the object.

The following rules apply:

- Both tables are derived data. They can be rebuilt from the content and the database at any time, so they must not contain anything else (e.g. no flag to ignore a broken shortcode).
- The status is only written by the code which resolves shortcodes when content is delivered, so it cannot differ from what users see.
- Shortcodes are resolved in the requested language, falling back to the default language of the region of the referenced object. Falling back does not count as broken. Content which is delivered as a fallback is always in the default language, so tracking each occurrence in the language of its content is sufficient.
- A shortcode is broken if the referenced object does not exist, is archived (also via an ancestor), is neither public in the requested nor in the default language, if resolving it fails, or if the shortcode does not reference a valid object at all.
- A target has no foreign key to the referenced object, so that it outlives it: a target whose object is gone is exactly a broken reference.
- References to pages of other regions are valid, references to contacts of other regions are not. The region on both tables allows to compare them.

## Consequences

- Counting and listing the broken shortcodes of a region and finding the content which references an object are plain indexed queries.
- The status can be outdated between a change of the referenced object and its next resolution. Targets are resolved again when their object changes, and a periodic rebuild limits the staleness when a change is missed.
- Until all content is migrated from links to shortcodes, linkcheck keeps tracking the remaining internal links, and the views have to combine both.
