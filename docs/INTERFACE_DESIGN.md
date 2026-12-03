# Interface Design

## Visual identity

ReviewWise uses a navy navigation panel, teal actions, a pale blue-gray canvas, and white content surfaces. Page headers introduce the current workspace and five clickable page buttons match the sidebar navigation.

| Element | Treatment |
|---|---|
| Navigation | Dark sidebar with brand mark and a highlighted current page |
| Page header | Navy/teal gradient, English title, purpose, and evidence-first workflow |
| Product context | White card with selected product and readable source name; full IDs under Source identifiers |
| Review cards | Escaped title, star-rating and purchase badges, original source text, and source ID |
| Primary actions | Teal buttons; native disabled, focus, and keyboard behavior retained |
| Reports | Separate reviewed-report, version-history, and task-approval tabs |
| Sentiment | Positive remains green and Negative remains red, with explicit count/percentage labels |
| Small screens | Narrower spacing, wrapping metadata and workflow items, and a single-column page header |

The LOCAL WORKSPACE label describes the local application mode. It is not an AI-connection indicator. The top navigation and sidebar share the same five page names and active page. Both provide native keyboard-accessible controls. Navigation alone does not submit forms or save unfinished edits.

## Files

- `frontend/app.py`: page headers, brand, context cards, source-card presentation, and native Streamlit controls.
- `frontend/assets/styles.css`: local stylesheet, colors, spacing, responsive rules, and focus styling.
- `.streamlit/config.toml`: native light theme and localhost server default.

No external fonts, stock images, JavaScript libraries, or remote design assets are required. The stylesheet is resolved relative to frontend/app.py rather than the terminal's working directory. Start Streamlit from the project root to load the project theme configuration.

## Source-content handling

Custom HTML is used for application-authored presentation only. Product names, dataset labels, review titles, and badge values are escaped before insertion. Review bodies remain plain text so embedded HTML or instruction-like text is displayed as data rather than executed.

Original review bodies, source identifiers, and star ratings are not rewritten by presentation changes. Submitted reports are read-only. Historical versions saved by earlier releases remain accessible; new review revisions are disabled.

## Accessibility and verification

Native inputs, semantic button labels, visible focus outlines, and text labels remain available. Sentiment categories have names and numbers in addition to color. Reduced-motion preferences disable transitions. Smaller-screen CSS avoids fixed-width headers and allows metadata to wrap.

Streamlit framework interaction checks used substituted API responses to verify read-only report rendering and all five navigation destinations. Browser screenshot rendering was unavailable in the development environment; verify the visual presentation in the intended local browser, especially narrow windows or user-customized themes. No live Gemini or model evaluation is implied by presentation checks.
