---
name: Meetings and Events Documentation
colors:
  primary: '#181818'
  on-primary: '#ffffff'
  background: '#ffffff'
  surface: '#ffffff'
  surface-container: '#f3f3f3'
  on-surface: '#282828'
  on-surface-variant: '#5d5d5d'
  link: '#101828'
typography:
  headline: {size: '30px', line: '42px', weight: 600, tracking: '-0.6px'}
  section: {size: '20px', line: '26px', weight: 600}
  lead: {size: '18px', line: '29px', weight: 400}
  body: {size: '16px', line: '25.6px', weight: 400}
spacing:
  header: '64px'
  contextual-navigation: '48px'
  article-to-outline: '48px'
  outline-width: '200px'
---

# Meetings and Events documentation design

## 1. Reference and visual character

The reference is the **Prompt engineering** article in OpenAI Developers. Its title and short introduction sit on a white reading surface between two navigation rails. Headings, spacing and inline links establish the hierarchy. Bordered surfaces contain examples and controls. [Official article](https://developers.openai.com/api/docs/guides/prompt-engineering)

The Google Labs extraction script rendered the live article in Chrome on 9 December 2026. Computed styles were sampled on the article itself. The desktop and mobile captures were inspected at 1920 × 1080 and 390 × 844. Additional viewport measurements established the navigation breakpoints. [Extraction skill](https://github.com/google-labs-code/stitch-skills/blob/main/plugins/stitch-design/skills/extract-design-md/SKILL.md) · [Desktop reference crop](assets/openai-docs-reference.png)

## 2. Colour and roles

The frontmatter records colours observed in the reference. The article background and side rails are white. The contextual navigation uses a light grey surface. Near-black headings carry more weight than the dark grey body text. The lead uses secondary grey. Underlines identify links within prose. A pale selection background in the left rail and a dark segment in the right outline show the current location.

## 3. Typography

OpenAI uses OpenAI Sans. This project uses its own locally available sans-serif stack. The measured desktop article title is 30/42 px at weight 600, with −0.6 px tracking. The article’s section headings are 20/26 px. The lead is 18/29 px and body text is 16/25.6 px. The mobile reference title is 26/39 px. Project wordmarks, section names and content remain specific to the hotel agent.

## 4. Components

- **Masthead and tabs.** The masthead carries the project name, language selector and repository link. The contextual strip links to the overview and architecture diagrams. The active tab has a short underline.
- **Left navigation.** Group related subjects and give the current section a rounded grey selection. The first two destinations are Overview and How it works.
- **Article and right outline.** Start with one H1, a short introduction and the mission. Use a simple list for capabilities, followed by the prototype scope. The right rail links to the current section’s subtopics. On smaller screens the contents control exposes the main navigation.
- **Engineering examples.** Reserve diagrams and code panels for material readers need to inspect. The enquiry diagram belongs in How it works. Keep references as ordinary text links.

## 5. Layout and responsive measurements

| Official article viewport | Observed geometry |
| --- | --- |
| 1440 px | A 64 px masthead above a 48 px contextual strip. A 218 px left rail. Article begins at x = 280 px and is 872 px wide. The 200 px right outline starts at x = 1200 px. |
| 1280 px | Both rails visible, article width 760 px. The right outline disappears at 1279 px. |
| 1024 px | Left rail and contextual navigation visible. Both disappear at 1023 px. |
| 390 px | One header and one reading column with 32 px side margins. |

The hotel guide adapts this geometry to its six sections and two languages. Its mobile contents menu and language links remain usable by keyboard. The reference captures describe the light appearance. Hover, focus and print treatments in this repository are project choices.

## 6. Implementation rules

Keep the English and French editions in the same order. Render **Overview** or **Vue d’ensemble** as the first article heading. Introduce the hotel team, its task and the decisions reserved for sales. Render **How it works** or **Fonctionnement de l’agent** as the next major heading. Preserve stable anchors when changing the copy, and verify both editions after regenerating the HTML.

## Diagrams and logo

The overview links to four interactive figures within the article. The AWS section opens with one diagram for chat and Outlook qualification. Its caption identifies the integrations still required for automatic email intake. AWS service icons identify the configured services. External providers sit outside the AWS account boundary. Selecting a component reveals its role and implementation evidence or design reference. The same information is available in an expandable list when JavaScript is disabled. The AWS diagram opens at full size and downloads as a standalone SVG. The French PDF covers the original case, enquiry and evaluation figures. Previous architecture URLs open the corresponding section of the guide. [Diagram sources and export instructions](architecture/DESIGN.md)

The masthead displays the gold Accor corporate logo from Accor’s image server, beside a label identifying the independent prototype. Preserve the mark’s original colours and 94:77 aspect ratio. © Copyright Accor SA. [Corporate website](https://group.accor.com/en) · [Original logo](https://images.group.accor.com/yrj0orc8tx24/7AvkRurt3J3B5kzDA6r9SS/0979bd2c6c093a3fd4dfc33c3dd8ca8a/logo.svg)
