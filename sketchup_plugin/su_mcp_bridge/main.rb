# frozen_string_literal: true

require 'sketchup.rb'
require_relative 'commands'
require_relative 'server'

module InteriorCadMcp
  DEFAULT_HOST = '127.0.0.1'
  DEFAULT_PORT = 9876

  class << self
    def server
      @server ||= BridgeServer.new(DEFAULT_HOST, DEFAULT_PORT)
    end

    def start_bridge
      server.start
    end

    def stop_bridge
      server.stop
    end

    def restart_bridge
      server.stop
      server.start
    end

    def setup_menu
      return if @menu_loaded

      menu = UI.menu('Extensions').add_submenu('Interior CAD MCP Bridge')
      menu.add_item('Start Bridge Server') { start_bridge }
      menu.add_item('Stop Bridge Server') { stop_bridge }
      menu.add_item('Restart Bridge Server') { restart_bridge }
      menu.add_separator
      menu.add_item('Status') do
        state = server.running? ? "RUNNING on #{server.host}:#{server.port}" : 'STOPPED'
        UI.messagebox("Interior CAD MCP Bridge v#{EXTENSION_VERSION}\nStatus: #{state}")
      end

      @menu_loaded = true
    end
  end

  unless file_loaded?(__FILE__)
    setup_menu
    # Auto-start bridge when SketchUp opens
    UI.start_timer(1.0, false) { start_bridge }
    file_loaded(__FILE__)
  end
end
