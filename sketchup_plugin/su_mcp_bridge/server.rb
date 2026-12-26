# frozen_string_literal: true

require 'socket'
require 'json'

module InteriorCadMcp
  # Main-thread non-blocking TCP JSON-lines server using UI.start_timer.
  # Never touches SketchUp API from a background thread (avoids native crashes).
  class BridgeServer
    attr_reader :host, :port

    POLL_INTERVAL_SEC = 0.05

    def initialize(host = '127.0.0.1', port = 9876)
      @host = host
      @port = port
      @tcp_server = nil
      @timer_id = nil
      @clients = []
      @buffers = {}
    end

    def running?
      !@tcp_server.nil?
    end

    def start
      return if running?

      base_port = @port
      last_err = nil
      (0..9).each do |offset|
        candidate = base_port + offset
        begin
          @tcp_server = TCPServer.new(@host, candidate)
          @port = candidate
          break
        rescue Errno::EADDRINUSE => e
          last_err = e
          next
        end
      end
      raise(last_err || 'No free TCP port in bridge range') unless @tcp_server

      @clients = []
      @buffers = {}
      @timer_id = UI.start_timer(POLL_INTERVAL_SEC, true) { poll_once }
      puts "[InteriorCadMcp] Bridge listening on #{@host}:#{@port}"
    rescue StandardError => e
      puts "[InteriorCadMcp] Failed to start bridge on #{@host}:#{@port}: #{e.message}"
      stop
    end

    def stop
      if @timer_id
        UI.stop_timer(@timer_id)
        @timer_id = nil
      end
      @clients.each do |sock|
        sock.close unless sock.closed?
      rescue StandardError
        nil
      end
      @clients.clear
      @buffers.clear
      if @tcp_server
        @tcp_server.close unless @tcp_server.closed?
        @tcp_server = nil
      end
      puts '[InteriorCadMcp] Bridge stopped'
    end

    private

    def poll_once
      return unless @tcp_server

      accept_new_clients
      read_client_messages
    rescue StandardError => e
      puts "[InteriorCadMcp] Poll error: #{e.class}: #{e.message}"
    end

    def accept_new_clients
      loop do
        client = @tcp_server.accept_nonblock
        @clients << client
        @buffers[client] = +''
      end
    rescue IO::WaitReadable, Errno::EAGAIN, Errno::EWOULDBLOCK
      nil
    rescue StandardError => e
      puts "[InteriorCadMcp] Accept error: #{e.message}"
    end

    def read_client_messages
      closed = []
      @clients.each do |client|
        if client.closed?
          closed << client
          next
        end

        begin
          loop do
            chunk = client.read_nonblock(65_536)
            @buffers[client] << chunk
          end
        rescue IO::WaitReadable, Errno::EAGAIN, Errno::EWOULDBLOCK
          # No more bytes ready right now
        rescue EOFError, Errno::ECONNRESET, Errno::EPIPE
          closed << client
          next
        end

        buf = @buffers[client]
        while (nl_idx = buf.index("\n"))
          line = buf.slice!(0..nl_idx).strip
          next if line.empty?

          response = handle_json_line(line)
          begin
            client.write("#{JSON.generate(response)}\n")
            client.flush
          rescue StandardError
            closed << client
            break
          end
        end
      end

      closed.uniq.each do |sock|
        @clients.delete(sock)
        @buffers.delete(sock)
        sock.close unless sock.closed?
      rescue StandardError
        nil
      end
    end

    def handle_json_line(line)
      req = JSON.parse(line)
      req_id = req['id']
      method_name = req['method'].to_s
      params = req['params'].is_a?(Hash) ? req['params'] : {}

      result = Commands.dispatch(method_name, params)
      { id: req_id, ok: true, result: result }
    rescue JSON::ParserError => e
      { id: nil, ok: false, error: "Invalid JSON request: #{e.message}" }
    rescue StandardError => e
      {
        id: defined?(req_id) ? req_id : nil,
        ok: false,
        error: "#{e.class}: #{e.message}",
        backtrace: Array(e.backtrace).first(5)
      }
    end
  end
end
