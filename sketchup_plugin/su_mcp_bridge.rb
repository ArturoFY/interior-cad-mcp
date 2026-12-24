# frozen_string_literal: true

require 'sketchup.rb'
require 'extensions.rb'

module InteriorCadMcp
  EXTENSION_ID = 'su_mcp_bridge'
  EXTENSION_VERSION = '0.1.0'

  unless file_loaded?(__FILE__)
    loader = File.join(__dir__, 'su_mcp_bridge', 'main.rb')
    ext = SketchupExtension.new('Interior CAD MCP Bridge', loader)
    ext.description = 'Local TCP JSON bridge connecting SketchUp 2025 to Antigravity Interior CAD MCP.'
    ext.version = EXTENSION_VERSION
    ext.copyright = '2026 ArturoFY'
    ext.creator = 'ArturoFY'
    Sketchup.register_extension(ext, true)
    file_loaded(__FILE__)
  end
end
