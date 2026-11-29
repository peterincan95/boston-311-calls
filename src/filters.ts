import type { MenuItem } from "./ColumnMenu";
import { DETAIL_MASK, NEIGHBORHOOD_MASK, NEIGHBORHOOD_SHIFT, type Meta, type Subject } from "./data";

/** Keeps the calls whose tag, with `mask` applied, equals `match`. */
export interface TagFilter {
  mask: number;
  match: number;
}

/**
 * A request filter: every call, a subject, one reason or one of its types. The data
 * calls each reason a "subject" (the unit calls are sorted by) and each subject a group.
 */
export interface Filter extends TagFilter {
  name: string;
  subjects: Subject[];
}

export interface Place extends TagFilter {
  name: string;
}

const ALL_TAGS = { mask: 0, match: 0 };
export const CITY_NAME = "Boston";

export const combineTags = (a: TagFilter, b: TagFilter): TagFilter => ({
  mask: a.mask | b.mask,
  match: a.match | b.match,
});

/**
 * Each reason's name as the app shows it, by id. Some reasons, such as "Administrative &
 * General Requests", sit under several subjects, so those names add their subject.
 */
export function reasonNames({ subjects, groups }: Meta) {
  const subjectsById = new Map(subjects.map((subject) => [subject.id, subject]));
  const uses = new Map<string, number>();
  for (const { name } of subjects) uses.set(name, (uses.get(name) ?? 0) + 1);
  const names = new Map<number, string>();
  for (const { name: group, subjects: ids } of groups) {
    for (const id of ids) {
      const { name } = subjectsById.get(id)!;
      names.set(id, uses.get(name)! > 1 || name === group ? `${name} (${group})` : name);
    }
  }
  return names;
}

function reasonItem(subject: Subject, groupName: string, fullName: string): MenuItem<Filter> {
  return {
    name: subject.name,
    value: { name: fullName, subjects: [subject], ...ALL_TAGS },
    section: "Reasons",
    parent: groupName,
    hint: "No further types",
    children: subject.details.map((detail) => ({
      name: detail.name,
      value: {
        name: `${fullName}: ${detail.name}`,
        subjects: [subject],
        mask: DETAIL_MASK,
        match: detail.id,
      },
      section: "Types",
      parent: subject.name,
      children: [],
    })),
  };
}

export function buildComplaintMenu(meta: Meta): MenuItem<Filter>[] {
  const { subjects, groups } = meta;
  const subjectsById = new Map(subjects.map((subject) => [subject.id, subject]));
  const names = reasonNames(meta);
  const allCalls: Filter = { name: "All requests", subjects, ...ALL_TAGS };

  return [
    {
      name: allCalls.name,
      value: allCalls,
      section: "Subjects",
      hint: "Every reason under every subject",
      pin: "start" as const,
      children: [],
    },
    ...groups.map(({ name, subjects: ids }) => {
      const members = ids.map((id) => subjectsById.get(id)!);
      return {
        name,
        value: { name, subjects: members, ...ALL_TAGS },
        section: "Subjects",
        children: members.map((subject) => reasonItem(subject, name, names.get(subject.id)!)),
      };
    }),
  ];
}

export function buildPlaceMenu({ neighborhoods }: Meta): MenuItem<Place>[] {
  const city: Place = { name: CITY_NAME, ...ALL_TAGS };
  return [
    {
      name: city.name,
      value: city,
      section: "City",
      pin: "start",
      children: [],
    },
    {
      name: "Neighborhoods",
      children: neighborhoods.map(({ id, name }) => ({
        name,
        value: { name, mask: NEIGHBORHOOD_MASK, match: id << NEIGHBORHOOD_SHIFT },
        section: "Neighborhoods",
        children: [],
      })),
    },
  ];
}

export const toWords = (text: string) => text.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);

/** Whether each query word starts a word in the name, so "tree" doesn't find "Street". */
export function matchesQuery(name: string, queryWords: string[]) {
  const nameWords = toWords(name);
  return queryWords.every((query) => nameWords.some((word) => word.startsWith(query)));
}
