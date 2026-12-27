const STORAGE_KEY = 'nautobot_topology.legend'
const LINE = 44
const ROW = 20
const PADDING = 12
const SVG = 'http://www.w3.org/2000/svg'

// vis-network draws this pattern if `dashes` is true.
const dashPattern = ({ dashes }) => (dashes === true ? [5, 5] : dashes || [])

// Browsers can deny access to the storage. The legend is open then.
function remember(open) {
    try {
        localStorage.setItem(STORAGE_KEY, open ? 'open' : 'closed')
    } catch {
        // Nothing depends on it.
    }
}

function wasClosed() {
    try {
        return localStorage.getItem(STORAGE_KEY) === 'closed'
    } catch {
        return false
    }
}

function svg(name, attributes) {
    const element = document.createElementNS(SVG, name)
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value)
    return element
}

function sample(entry) {
    const middle = ROW / 2
    const image = svg('svg', { width: LINE, height: ROW, 'aria-hidden': true })
    image.append(
        svg('line', {
            x1: 0,
            y1: middle,
            x2: entry.arrows ? LINE - 8 : LINE,
            y2: middle,
            stroke: entry.color,
            'stroke-width': entry.width,
            'stroke-dasharray': dashPattern(entry).join(' ')
        })
    )
    if (entry.arrows) {
        const points = `${LINE - 9},${middle - 5} ${LINE},${middle} ${LINE - 9},${middle + 5}`
        image.append(svg('polygon', { points, fill: entry.color }))
    }
    return image
}

/** Explains the lines of the current topology in a panel that the user can close. */
export function setUpLegend(panel) {
    let entries = []
    panel.open = !wasClosed()
    // The event also fires when the script opens the panel, which changes nothing.
    panel.addEventListener('toggle', () => remember(panel.open))

    return {
        show(legend) {
            entries = legend
            panel.hidden = !entries.length
            panel.querySelector('ul').replaceChildren(
                ...entries.map((entry) => {
                    const item = document.createElement('li')
                    item.append(sample(entry), entry.label)
                    return item
                })
            )
        },

        /** Draw the legend at the bottom left of an image, unless the user has closed it. */
        drawOn(context, height) {
            if (!entries.length || !panel.open) return
            const style = getComputedStyle(panel)
            context.font = `13px ${style.fontFamily}`
            const text = Math.max(...entries.map(({ label }) => context.measureText(label).width))
            const boxHeight = entries.length * ROW + 2 * PADDING
            const top = height - boxHeight - PADDING

            context.fillStyle = style.backgroundColor
            context.strokeStyle = style.borderTopColor
            context.lineWidth = 1
            context.beginPath()
            context.rect(PADDING, top, LINE + text + 3 * PADDING, boxHeight)
            context.fill()
            context.stroke()

            context.textBaseline = 'middle'
            entries.forEach((entry, index) => {
                const left = 2 * PADDING
                const y = top + PADDING + (index + 0.5) * ROW
                const right = left + LINE
                context.strokeStyle = entry.color
                context.lineWidth = entry.width
                context.setLineDash(dashPattern(entry))
                context.beginPath()
                context.moveTo(left, y)
                context.lineTo(entry.arrows ? right - 8 : right, y)
                context.stroke()
                context.setLineDash([])
                if (entry.arrows) {
                    context.fillStyle = entry.color
                    context.beginPath()
                    context.moveTo(right - 9, y - 5)
                    context.lineTo(right, y)
                    context.lineTo(right - 9, y + 5)
                    context.fill()
                }
                context.fillStyle = style.color
                context.fillText(entry.label, right + PADDING, y)
            })
        }
    }
}
