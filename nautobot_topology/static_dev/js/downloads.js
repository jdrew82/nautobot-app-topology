import { currentParameters } from './address.js'
import { getText } from './api.js'

function download(url, name) {
    const link = document.createElement('a')
    link.href = url
    link.download = name
    document.body.appendChild(link)
    link.click()
    link.remove()
}

export function downloadImage(container, legend) {
    const canvas = container.querySelector('canvas')
    if (!canvas) return
    // Draw on a copy, because the legend is not part of the diagram's canvas.
    const image = document.createElement('canvas')
    image.width = canvas.width
    image.height = canvas.height
    const context = image.getContext('2d')
    // Without a background, the names of the nodes are unreadable in some image viewers.
    const { backgroundColor } = getComputedStyle(container)
    context.fillStyle = backgroundColor === 'rgba(0, 0, 0, 0)' ? '#fff' : backgroundColor
    context.fillRect(0, 0, image.width, image.height)
    context.drawImage(canvas, 0, 0)
    const scale = canvas.width / canvas.clientWidth
    context.scale(scale, scale)
    legend.drawOn(context, canvas.clientHeight)
    download(image.toDataURL('image/png'), 'topology.png')
}

export async function downloadXml() {
    const xml = await getText(`plugins/topology/xml-export/?${currentParameters()}`)
    const url = URL.createObjectURL(new Blob([xml], { type: 'application/xml' }))
    download(url, 'topology.xml')
    URL.revokeObjectURL(url)
}
